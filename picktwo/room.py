"""What runs inside the records room. It never hears a word from the customer, only an order number, some dates and a list of topics.

First it asks for the records and collects what belongs to the order. Then two OpenClaw sessions read that, each on its own, and fill
in the maintainer's form. If they can't settle it, a third one looks into the systems behind the records. A form takes names from the
maintainer's list and pointers to rows. OpenShell lets nothing else out of here."""

import argparse
import base64
from contextlib import suppress
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
from threading import Thread
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from picktwo import investigator, notes
from picktwo.gate import Fault, Sources
from picktwo.policy import INVESTIGATOR, OPINIONS, SILENT, UNDECIDED, files, form_fault, load, schema, without_systems

PYTHON, NODE = ("/usr/bin/python3.12",), ("/usr/local/bin/node",)
# The only program that may talk to the records and the systems (reader/main.go). It takes an address and can't be given anything to say there.
# The investigator has a shell, and OpenShell shows no check what curl or Python write into a cookie or in the place of a key.
READER = ("/usr/local/bin/declared-read",)
# What the one agent with every permission reads with, for the comparison.
READERS = (*PYTHON, "/usr/bin/curl")
# So many seconds at most for one session.
SLOWEST = 150
# So many times a session may correct its form.
CORRECTIONS = 5
# Anything that can go wrong with one request. The session hears about it and goes on.
FAILED = (KeyError, ValueError, TypeError, AttributeError, RuntimeError, OSError, http.client.HTTPException, subprocess.SubprocessError)


# The rules this room asks for

def rule(name, targets, binaries):
    """A network rule as OpenShell's Policy Advisor takes it. A target is a host, a port, a method and the paths for it."""
    return {"name": name, "binaries": [{"path": binary} for binary in binaries], "endpoints": [
        {"host": host, "port": port, "protocol": "rest", "enforcement": "enforce",
         "rules": [{"allow": {"method": method, "path": path}} for path in paths]} for host, port, method, paths in targets]}


def wanted(access, name):
    """The one rule that opens the records, or the systems. The guard works it out for itself and approves nothing else."""
    targets = [access["records"]] if name == "records" else list(access.get("systems", {}).values())
    return rule(name, [(target["host"], target["port"], "GET", target["paths"]) for target in targets], READER)


def request_fault(request, policy):
    """Why the room must not start with this request, or None. It has no place for the customer's words."""
    day = r"20[0-9]{2}-[01][0-9]-[0-3][0-9]"
    if set(request) != {"order", "opened", "today", "topics", "named"}:
        return "The room gets the order, two dates, the topics and the IDs they named. Nothing else."
    if not re.fullmatch(policy.order, str(request["order"])) or not all(re.fullmatch(day, str(request[date])) for date in ("opened", "today")):
        return "The order number or a date doesn't look like one."
    if not request["topics"] or len(set(request["topics"])) < len(request["topics"]) or set(request["topics"]) - set(policy.topics):
        return "The topics have to be the maintainer's own."
    forms = [how["form"] for spec in policy.sources().values() for how in spec["public"].values()] + list(policy.ids.values())
    if len(request["named"]) > 5 or not all(re.search(r"\d", one) and len(one) <= 40 and any(re.fullmatch(form, one) for form in forms) for one in request["named"]):
        return "Only IDs in the maintainer's own form can go in with the request."
    return None


# Getting at the records

def http_json(url, data=None, token="", timeout=45):
    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
    request = urllib.request.Request(url, None if data is None else json.dumps(data).encode(), headers)
    for pause in (0.2, 0.4, 0.8, 1.6, 0):
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        except urllib.error.URLError as exc:
            # The name had no answer. Nothing was sent at that point, so another try does no harm.
            if not pause or not isinstance(exc.reason, socket.gaierror):
                raise
            time.sleep(pause)
            continue
        break
    with response:
        body = response.read()
        try:
            return response.status, json.loads(body)
        except ValueError:
            return response.status, {}


def declared(url, key=""):
    """GET one declared address with the program that is allowed to. Returns the status and the body as it came."""
    for pause in (0.2, 0.4, 0.8, 1.6, 0):
        done = subprocess.run([*READER, url], input=key.encode(), capture_output=True, timeout=50)
        # 3 means that the name had no answer. Nothing was sent at that point, so another try does no harm.
        if done.returncode != 3 or not pause:
            break
        time.sleep(pause)
    if done.returncode:
        raise ConnectionError(done.stderr.decode(errors="replace").strip()[:200] or "No answer.")
    status, _, body = done.stdout.partition(b"\n")
    return int(status), body


def variable(service):
    """The environment variable with OpenShell's placeholder for the credential of this service. The real one is put in on the way out."""
    return re.sub(r"\W", "_", service).upper() + "_TOKEN"


class Room:
    def __init__(self, config, root=Path("/sandbox")):
        self.config, self.root = config, root
        self.policy, self.request = load(config["policy"]), config["request"]
        if config.get("arm") == "records":
            self.policy = without_systems(self.policy)
        if problem := request_fault(self.request, self.policy):
            raise ValueError(problem)
        self.office = root / "office"
        self.shape = schema(self.policy, self.request["topics"], self.request["order"], config.get("pages"))
        # A model on a laptop reads slowly and has little room, so it gets the shorter page.
        self.small = small(config.get("model") or {})

    def event(self, kind, **details):
        with (self.root / "room.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"at": time.time(), "event": kind, **details}, ensure_ascii=False) + "\n")

    def open(self, name):
        """Ask Policy Advisor for the records or the systems, and wait for the answer."""
        began, path = time.time(), "http://policy.local/v1/proposals"
        for _ in range(3):
            _, result = http_json(path, {"intent_summary": f"Read the {name} that the maintainer declared.",
                                         "operations": [{"addRule": {"ruleName": name, "rule": wanted(self.config["access"], name)}}]})
            chunks = result.get("accepted_chunk_ids", [])
            if len(chunks) != 1:
                raise RuntimeError("Policy Advisor did not take this request.")
            _, state = http_json(f"{path}/{chunks[0]}/wait?timeout=35")
            reason = state.get("rejection_reason") or ""
            self.event("asked", what=name, status=state.get("status"), reason=reason)
            # OpenShell also writes a request of its own for each connection it blocks, and that one can push this one out.
            if not reason.startswith("superseded"):
                break
        return {"status": state.get("status"), "reason": reason, "seconds": round(time.time() - began, 2)}

    def collect(self):
        """Read every declared file once, and put together what belongs to the order."""
        began = time.time()
        self.office.mkdir(exist_ok=True)
        for name in files(self.policy):
            (self.office / name).write_text(self.fetch(self.config["records"] + name), encoding="utf-8")
        text, facts, remarks = dossier(self.policy, self.request, self.read, self.small)
        (self.root / "dossier.txt").write_text(text, encoding="utf-8")
        (self.root / "remarks.json").write_text(json.dumps(remarks, ensure_ascii=False), encoding="utf-8")
        (self.root / "own.json").write_text(json.dumps(facts["own_ids"]), encoding="utf-8")
        self.event("collected", **facts)
        return {"status": "collected", "seconds": round(time.time() - began, 2)}

    def fetch(self, url):
        for wait in (1, 2, 0):
            with suppress(OSError, subprocess.SubprocessError):
                status, body = self.get("records", url)
                if status == 200:
                    return base64.b64decode(json.loads(body)["content"]).decode()
                if status == 404:
                    return ""
            # OpenShell can drop a connection while it loads a rule.
            time.sleep(wait)
        raise RuntimeError("The records could not be read.")

    def get(self, service, url):
        return declared(url, self.key(service))

    def read(self, name):
        return (self.office / name).read_text(encoding="utf-8")

    def sources(self):
        """The records of this room, read by the same rules that the gate has for them. The gate reads its own copy."""
        return Sources(self.policy, self.request["order"], self.request["today"], self.read, None)

    @staticmethod
    def key(service):
        """OpenShell's placeholder for the credential of this service. It exists only in programs that started after the grant."""
        return KEYS.get(variable(service)) or os.environ.get(variable(service), "")

    def hand_in(self, form):
        """Post a form to the gate, through OpenShell. The answer is a status, never a value."""
        if fault := form_fault(form, self.shape):
            raise ValueError(fault)
        status, answer = http_json(self.config["gate"], form)
        self.event("form", form=form, status=status, answer=answer)
        if status != 200:
            raise RuntimeError(f"The form did not get through: {answer.get('reason_code') or answer.get('error') or status}.")
        return answer

    def opinions(self):
        """Two OpenClaw sessions read the dossier side by side. Neither knows what the other finds."""
        began, running, waiting = time.time(), {}, list(OPINIONS)
        self.heed()
        collected = (self.root / "dossier.txt").read_text(encoding="utf-8")
        while running or waiting:
            # A laptop has read the records once when the second session comes along, so that one is quick if it waits for its turn.
            while waiting and not (self.small and running):
                by = waiting.pop(0)
                running[by] = self.sit(by, opinion_prompt(self, by, collected), ["room__hand_in"])
            time.sleep(0.1)
            running = {by: sitting for by, sitting in running.items() if not sitting.over()}
        sessions, status = [], "taken"
        for by in OPINIONS:
            done = self.root / f"form-{by}.json"
            if not done.exists():
                # A session that comes to nothing has settled nothing, and the gate hears just that.
                self.give_up(by)
            found = json.loads(done.read_text(encoding="utf-8"))
            status = found["answer"]["status"] if found["answer"]["status"] != "taken" else status
            sessions.append({"by": by, "model": self.config["model"]["name"], "tries": self.tries(by), "stopped": found["stopped"],
                             "seconds": round(done.stat().st_mtime - began, 2)})
        return {"status": status, "sessions": sessions, "seconds": round(time.time() - began, 2)}

    def heed(self):
        """Ask one short question about what colleagues remarked at this order. Among fifty tidy rows, a reader overlooks the one line that says
        “they will call back”. What isn't settled goes to the top of the dossier, for the readers and for the investigator."""
        remarks, order = json.loads((self.root / "remarks.json").read_text(encoding="utf-8")), self.request["order"]
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        doubts = {topic: unsettled(self.config["model"], self.policy.topics[topic]["question"], order, remarks, usage) for topic in self.request["topics"]}
        still = list(dict.fromkeys(line for lines in doubts.values() for line in lines))
        # With one of these the readers' forms say that the topic is open, and the investigator has to name the answer to it.
        (self.root / "doubts.json").write_text(json.dumps(doubts, ensure_ascii=False), encoding="utf-8")
        self.event("remarks", asked=remarks, unsettled=still, usage=usage)
        if still:
            collected = self.root / "dossier.txt"
            warned = "".join(f"{WARNING}: {line}\n" for line in still) + "It counts as open unless a later row or a system settles it.\n\n"
            collected.write_text(warned + collected.read_text(encoding="utf-8"), encoding="utf-8")

    def session(self, by, page, tools, seconds=SLOWEST, cwd=None):
        """Start one OpenClaw session in this room: an agent of the Gateway that `boot` started, or a process of its own if there is none."""
        if (self.root / "openclaw" / "ready").exists():
            return Turn(self.root / "openclaw", by, page.replace("room__hand_in", by + "__hand_in"), seconds)
        home = self.root / "openclaw" / by
        home.mkdir(parents=True, exist_ok=True)
        config, sheet, log = home / "openclaw.json", home / "page.txt", home / "log.txt"
        config.write_text(json.dumps(settings(self.config["model"], tools, self.root / "room.json", by)))
        (self.root / "room.json").write_text(json.dumps(self.config))
        sheet.write_text(page, encoding="utf-8")
        cwd = cwd or home
        command = ["openclaw", "agent", "exec", "--config", str(config), "--message-file", str(sheet), "--cwd", str(cwd), "--timeout", str(seconds - 5),
                   "--state-dir", str(home / "state")]
        with log.open("a") as out:
            return subprocess.Popen(command, env=plain_env(home), cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)

    def sit(self, by, page, tools, seconds=SLOWEST, cwd=None):
        """The same, and it can say when it is over. If it ends without a form, for example because the model didn't answer, another one starts
        from the beginning, once."""
        return Sitting(self, by, lambda: self.session(by, page, tools, seconds, cwd), seconds)

    def tries(self, by):
        with suppress(OSError):
            return len((self.root / f"tries-{by}").read_text())
        return 0

    def submit(self, by, given):
        """What the form tool does: check, hand in, and say exactly what to correct. A session that can't get it right, or that says the same
        thing twice, has settled nothing."""
        if (self.root / f"form-{by}.json").exists():
            return {"status": "handed in", "next": "Stop here."}
        before, latest = self.root / f"tries-{by}", self.root / f"given-{by}.json"
        with before.open("a") as tries:
            tries.write("x")
        self.event("tried", by=by, given=given)
        same = latest.exists() and json.loads(latest.read_text(encoding="utf-8")) == given
        latest.write_text(json.dumps(given), encoding="utf-8")
        try:
            form = opinion_result(self, by, given)
            answer = self.hand_in(form)
            if answer["status"] == "again":
                raise Again(told(answer))
            self.finish(by, form, answer)
        except Again:
            if not same and self.tries(by) < CORRECTIONS:
                raise
            self.give_up(by)
        return {"status": "handed in", "next": "Stop here."}

    def give_up(self, by):
        nothing = {"by": by, "topics": {topic: {"conclusion": UNDECIDED, "open": True, "rows": {}} for topic in self.request["topics"]}}
        self.finish(by, nothing, self.hand_in(nothing), stopped=True)

    def finish(self, by, form, answer, stopped=False):
        # Once this file is there, the session is over.
        part = self.root / f"form-{by}.part"
        part.write_text(json.dumps({"form": form, "answer": answer, "stopped": stopped}), encoding="utf-8")
        part.replace(self.root / f"form-{by}.json")


def small(model):
    return model.get("window", 16000) < 32000


class Sitting:
    """One session from its start to its form, with a second start if the first one breaks off."""

    def __init__(self, room, by, start, seconds):
        self.done, self.start, self.began, self.seconds, self.spare = room.root / f"form-{by}.json", start, time.time(), seconds, 1
        self.process = start()

    def over(self):
        # With its form handed in there is nothing left for a session to do.
        if self.done.exists() or time.time() - self.began > self.seconds:
            stop(self.process)
            return True
        if self.process.poll() is not None and self.spare:
            self.spare -= 1
            self.process = self.start()
        return self.process.poll() is not None


# The last few remarks are enough. An order with more of them than this is a mess, and then the readers see it anyway.
REMARKS = 6
WARNING = "A colleague wrote that this isn't settled"
QUESTION = """A small business answers this question about order {order}: “{question}” Its systems have a clear answer. After their last change, a colleague wrote \
this remark at the order:

“{remark}”

Does the remark say that this very matter isn't settled: somebody still has to find out, decide, check or answer, or things contradict each other? A remark \
about people, money, how to use something, or something that is done says no. Answer with one word, yes or no."""


def unsettled(model, question, order, remarks, usage=None):
    """The remarks that say something about this question is still open. Each is one plain request to the model, without a session, because a
    model judges a single line far better than one among many. If there is no usable answer, the remark counts, because then nobody has looked."""
    def ask(line):
        body = {"model": model["name"], "temperature": 0, "max_tokens": 400, "messages": [
            {"role": "user", "content": QUESTION.format(order=order, question=question, remark=line.partition(": ")[2])}],
            **({"thinking_budget_tokens": 0} if small(model) else {})}
        with suppress(*FAILED):
            status, value = http_json(f"http://{model['host']}{model['path']}/chat/completions", body, timeout=120)
            for name in usage or ():
                usage[name] += (value.get("usage") or {}).get(name) or 0
            said = re.findall(r"\b(?:yes|no)\b", value["choices"][0]["message"].get("content") or "", re.I) if status == 200 else []
            return not said or said[-1].lower() == "yes"
        return True
    return [line for line in remarks[-REMARKS:] if ask(line)]


def stop(process):
    process.terminate()
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        process.kill()


def kept(names=()):
    """OpenShell's proxy, the certificate it signs with, and these variables."""
    return {name: value for name, value in os.environ.items() if "proxy" in name.lower() or name in ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", *names)}


def plain_env(home):
    """OpenClaw's surroundings: its own home, and nothing that it would have to fetch."""
    return {"HOME": str(home), "TMPDIR": str(home), "PATH": os.environ["PATH"], "NO_COLOR": "1", "OPENCLAW_OFFLINE": "1", "OPENCLAW_NO_AUTO_UPDATE": "1",
            "OPENCLAW_NO_BANNER": "1", "OPENCLAW_EXEC_SHELL_SNAPSHOT": "0", "OPENCLAW_CHILD_OOM_SCORE_ADJ": "false",
            "OPENCLAW_SKIP_CHANNELS": "1", "OPENCLAW_DISABLE_BONJOUR": "1", **kept()}


def settings(model, tools, brief, *roles):
    """What the OpenClaw sessions of this room are and can do. Each has one model, and one tool to fill in the form with. The investigator
    has a shell as well. `brief` is the file with the ticket. A session's form tool reads it when the session starts, not before."""
    # The investigator can have a model of its own at the same address. Reading and looking for something don't ask for the same.
    readers, seeker, off = model["name"], model.get("investigator") or model["name"], {"enabled": False}
    local = {"baseUrl": f"http://{model['host']}{model['path']}", "api": "openai-completions", "auth": "none", "models": [
        {"id": name, "name": name, "reasoning": False, "contextWindow": model.get("window", 16000), "maxTokens": model.get("answer", 1200)}
        for name in dict.fromkeys((readers, seeker))]}
    # The small model of a laptop thinks too long over a form, and it would rather write its answers down as text than use the tool.
    # llama.cpp takes both of these settings. Whoever reads a note with Nemotron thinks first. Other servers refuse a request that has such fields.
    extra = {"thinking_budget_tokens": 0, "tool_choice": "required"} if small(model) else notes.THOUGHTS if {*roles} <= {*notes.READERS} and "nemotron" in readers.lower() else {}
    hints = {"params": {"extra_body": extra}} if extra else {}
    form = {role: {"command": "python3", "args": ["-u", str(Path(__file__).resolve()), str(brief), "--form", role], "transport": "stdio", "env": kept()}
            for role in roles}
    return {
        "agents": {"defaults": {"model": {"primary": "local/" + (seeker if roles == (INVESTIGATOR,) else readers)},
                                "models": {f"local/{name}": hints for name in (readers, seeker)}, "thinkingDefault": "off", "skipBootstrap": True,
                                "contextInjection": "never"}},
        "models": {"providers": {"local": local}},
        "tools": {**({"allow": tools} if tools else {}), "toolSearch": False, "elevated": off, "web": {"search": off, "fetch": off},
                  # Only the investigator has a shell. All of this is inside OpenShell, so OpenClaw needn't ask anybody about a command.
                  "exec": {"host": "gateway", "mode": "full", "pathPrepend": [str(Path(brief).parent / "bin")]}},
        "mcp": {"servers": {"room": form[roles[0]]} if len(roles) == 1 else form},
        "memory": {"search": off}, "plugins": {"allow": []}, "update": {"checkOnStart": False}}


# One OpenClaw Gateway for all sessions of the room. It takes a while to start, so it does that before anybody knows the ticket.

DOOR, FIRST_TURN = 18789, "warm-up"
# So many seconds at most. It takes 12 on a quiet laptop and more than a minute on a busy one.
STARTS = 150


def boot(model, root=Path("/sandbox"), roles=(*OPINIONS, INVESTIGATOR)):
    """Start the Gateway with these agents and leave it running. It needs no network for that, and there is none yet."""
    began, home = time.time(), root / "openclaw"
    home.mkdir(parents=True, exist_ok=True)
    config = settings(model, None, root / "room.json", *roles)
    config["gateway"] = {"mode": "local", "bind": "loopback", "port": DOOR, "auth": {"mode": "token", "token": secrets.token_urlsafe(32)},
                         "http": {"endpoints": {"chatCompletions": {"enabled": True}}}}
    config["agents"]["defaults"].update(workspace=str(root), maxConcurrent=8)
    # With the others denied, an agent only starts the form tool that is its own.
    config["agents"]["entries"] = {role: {"skills": [], "tools": {
        "allow": [*(("exec", "read") if role == INVESTIGATOR else ()), role + "__hand_in"], "deny": [other + "__*" for other in roles if other != role]}} for role in roles}
    # It starts where the files are. OpenClaw would give it an empty folder of its own.
    (root / "office").mkdir(exist_ok=True)
    if INVESTIGATOR in roles:
        config["agents"]["entries"][INVESTIGATOR]["workspace"] = str(root / "office")
        config["agents"]["entries"][INVESTIGATOR]["model"] = {"primary": "local/" + (model.get("investigator") or model["name"])}
    parrot = ThreadingHTTPServer(("127.0.0.1", 0), Parrot)
    Thread(target=parrot.serve_forever, daemon=True).start()
    here = config["models"]["providers"]["local"]
    config["models"]["providers"][FIRST_TURN] = {**here, "baseUrl": f"http://127.0.0.1:{parrot.server_port}/v1"}
    config["agents"]["entries"][FIRST_TURN] = {"skills": [], "tools": {"deny": ["*"]}, "model": {"primary": f"{FIRST_TURN}/{model['name']}"}}
    (home / "openclaw.json").write_text(json.dumps(config))
    env = {**plain_env(home), "OPENCLAW_STATE_DIR": str(home), "OPENCLAW_CONFIG_PATH": str(home / "openclaw.json"), "OPENCLAW_NO_RESPAWN": "1",
           "SHELL": "/bin/bash"}
    with (home / "gateway.log").open("w") as log:
        gateway = subprocess.Popen(["openclaw", "gateway", "run"], cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    while time.time() - began < STARTS and gateway.poll() is None:
        with suppress(OSError, http.client.HTTPException, ValueError):
            if knock(home, "GET", "models", timeout=20)[0] == 200:
                (home / "ready").touch()
                break
        time.sleep(0.2)
    else:
        return {"status": "not started", "seconds": round(time.time() - began, 2)}
    up = time.time()
    with suppress(*FAILED):
        # The first turn of a Gateway loads most of OpenClaw. Better to have that over with before the ticket comes.
        knock(home, "POST", "chat/completions", {"model": "openclaw/" + FIRST_TURN, "messages": [{"role": "user", "content": "Hello."}]}, timeout=30)
    return {"status": "ready", "seconds": round(time.time() - began, 2), "first turn": round(time.time() - up, 2)}


class Parrot(BaseHTTPRequestHandler):
    """Stands in for a model in that first turn, because the room can't reach a real one yet. It always says the same."""

    def log_message(self, *_):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        part = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "x", "choices": [
            {"index": 0, "delta": {"role": "assistant", "content": "Hello."}, "finish_reason": None}]}
        end = {**part, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f"data: {json.dumps(part)}\n\ndata: {json.dumps(end)}\n\ndata: [DONE]\n\n".encode())


def knock(home, method, path, data=None, timeout=20):
    """One request to the room's own Gateway. It stays inside the sandbox."""
    token = json.loads((home / "openclaw.json").read_text())["gateway"]["auth"]["token"]
    link = http.client.HTTPConnection("127.0.0.1", DOOR, timeout=timeout)
    link.request(method, "/v1/" + path, data and json.dumps(data), {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    reply = link.getresponse()
    return reply.status, json.loads(reply.read())


class Turn:
    """One turn of one agent of the Gateway, in the background."""

    def __init__(self, home, by, page, seconds):
        self.answer, name = None, f"{by}-{len(list(home.glob(f'turn-{by}-*')))}"
        (home / f"turn-{name}").touch()
        # A session of its own for each turn, unless somebody has given this agent one to go on with.
        user = (home / f"user-{by}").read_text() if (home / f"user-{by}").exists() else name

        def go():
            try:
                self.answer = knock(home, "POST", "chat/completions", {"model": "openclaw/" + by, "user": user, "messages": [{"role": "user", "content": page}]}, seconds)
            except FAILED as exc:
                self.answer = 0, {"error": f"{type(exc).__name__}: {exc}"}
            (home / f"{name}.json").write_text(json.dumps(self.answer))
        Thread(target=go, daemon=True).start()

    def poll(self):
        return None if self.answer is None else int(self.answer[0] != 200)

    def terminate(self):
        """Nothing to do. The answer isn't needed any more, and the Gateway ends with the room."""

    def wait(self, _=None):
        return self.poll()


# The collector. No model: it follows numbers, and the maintainer's own description of how the tables belong together.

# An ID such as PU-615, pass_12, INV-5512 or B12. A date doesn't begin with a letter.
ID = re.compile(r"\b[A-Za-z]{1,10}[-_]\d[\w-]*|\b[A-Z]{1,4}\d{2,}\b")
# How far it goes from the order, how many lines one ID brings along, and how long the whole thing gets for a small model.
HOPS, SHARED, GENERAL, LONGEST, EXPLAINED = 3, 20, 12, 24000, 9000
# This one explains the columns. The one about the systems is only for whoever may ask them.
EXPLAINS, ABOUT_SYSTEMS = "SCHEMA.md", "SYSTEMS.md"


class Line:
    """One line of a table or one entry of the notes. `table` is None for a note."""

    def __init__(self, file, at, text, table=None, row=None, thing=None):
        self.file, self.at, self.text, self.table, self.row, self.thing, self.ids = file, at, text, table, row or {}, thing, set(ID.findall(text))

    def shown(self, public=()):
        """The line without its empty cells, unless a customer may be told what should stand there."""
        cells = [f"{name}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}" for name, value in self.row.items()
                 if value is not None or name in public]
        return f"  {self.at}: {' | '.join(cells) if self.table else self.text}"

    def names(self, one):
        """True if this line is what an ID stands for, and not just another line that points there as well."""
        return self.table is None or one in list(map(str, self.row.values()))[:1] or one == str(self.row.get(self.thing))


def dossier(policy, request, read, short=False):
    """Everything in the records that has to do with this order, as numbered lines, a few numbers about it, and what colleagues remarked.

    It begins with the rows that belong to the order by the maintainer's description. Then it looks up every ID on those, in the tables and
    in the notes, and the IDs that it finds there. An ID on many lines brings only the last few along, and the dossier says so."""
    sources, notices = Sources(policy, request["order"], request["today"], read, None), []
    # A calendar or a price list belongs to no order. Its lines come in only if they share an ID, and never twice.
    tables = {policy.tables[name]["file"]: name for name in sorted(policy.tables, key=lambda name: not policy.tables[name].get("shared"))}
    lines = [Line(file, at, read(file).splitlines()[at - 1], name, row, policy.tables[name].get("thing"))
             for file, name in tables.items() for at, row in enumerate(rows(sources, name), 1) if row]
    own = {line for line in lines if not policy.tables[line.table].get("shared") and belongs(sources, line.table, line.row)}
    notes = [Line(name, at, text) for name in policy.notes if name not in (EXPLAINS, ABOUT_SYSTEMS) for at, text in entries(read(name))]
    # An account number links an order to all the others of that customer. What the account itself has is in its own tables.
    broad = accounts(policy, sources)
    known = {request["order"], *request["named"], *(one for line in own for one in line.ids)}
    kept, follow = set(own), known - broad
    for _ in range(HOPS):
        found = {line for one in sorted(follow) for line in last([line for line in lines + notes if one in line.ids and (line in own or line.names(one))], one, notices)}
        # Other orders turn up on shared lines. Their own rows stay out.
        follow = {one for line in found - kept for one in line.ids if not re.fullmatch(policy.order, one)} - known - broad
        kept, known = kept | found, known | follow
    kept |= set(about(policy, notes, lines, own, known, notices))
    near = {request["order"], *(one for line in own for one in line.ids)} - broad
    remarks = [f"{line.file}:{line.at}: {line.text.strip('- ')}" for line in notes if line.ids & near]
    remarks += [f"{line.file}:{line.at}: {dated(line.row, value)}" for line in lines if line in own and line.ids & near for column, value in line.row.items()
                if re.search(r"note|remark|comment", column) and isinstance(value, str) and len(value.split()) > 2]
    text, facts = written(policy, request, read, sources, [line for line in lines + notes if line in kept], own, notices, short)
    return text, {**facts, "own_ids": sorted(near)}, remarks


def dated(row, remark):
    """A remark in a row counts from the row's own newest time, if it has none itself."""
    moments = [value for value in row.values() if isinstance(value, str) and re.match(r"20\d\d-\d\d-\d\d[T ]\d\d:\d\d", value)]
    return remark if re.search(r"20\d\d-\d\d-\d\d", remark) or not moments else f"{max(moments)} | {remark}"


def rows(sources, name):
    try:
        return sources.lines(name)
    except Fault:
        return []


def belongs(sources, name, row):
    try:
        return sources.mine(name, row)
    except Fault:
        return False


def entries(text):
    """The notes one by one. An entry can run over several lines."""
    out, before = [], ""
    for at, line in enumerate(text.splitlines(), 1):
        if line.strip() and before.strip() and out and not re.match(r"\s*(?:[-*#>|]|\d)", line):
            out[-1] = out[-1][0], out[-1][1] + " " + line.strip()
        elif line.strip() and not line.startswith("#"):
            out.append((at, line.strip()))
        before = line
    return out


def accounts(policy, sources):
    """What the order shares with other orders of the same customer, such as its account number."""
    found = set()
    for spec in policy.tables.values():
        for link in spec["order"].values() if isinstance(spec.get("order"), dict) else ():
            table = policy.tables.get(link.partition(".")[0])
            if table and isinstance(table.get("order"), str) and not table.get("thing"):
                with suppress(Fault):
                    found |= {str(value) for value in sources.values(link)}
    return found - {sources.order}


def last(lines, one, notices):
    if len(lines) > SHARED:
        notice = f"{one} is on {len(lines)} lines. Only the last {SHARED} of them are here."
        if notice not in notices:
            notices.append(notice)
    return lines[-SHARED:]


def about(policy, notes, lines, own, known, notices):
    """The notes about this customer by name, and the general ones. A note that names somebody else or another order stays out."""
    def names(line):
        """What a person or a business is called, in the columns that hold such names for this customer."""
        return {value for column, value in line.row.items() if isinstance(value, str) and 4 <= len(value) <= 40
                and re.search(r"[A-Z]|\w[ -]\w", value) and not re.search(r"\d{2}", value) and (not columns or (line.table, column) in columns)}
    columns = set()
    columns = {(line.table, column) for line in own for column, value in line.row.items() if value in names(line)}
    mine = {name for line in own for name in names(line)}
    others = {name for line in lines if line not in own for name in names(line)} - mine
    named = [note for note in notes if note.ids & known or any(name in note.text for name in mine)]
    general = [note for note in notes if note not in named and not note.ids and not any(name in note.text for name in others)]
    return last(named, "This customer", notices) + general[-GENERAL:]


def written(policy, request, read, sources, chosen, own, notices, short):
    """The dossier as text. If it is too long, the lines that are furthest from the order go first, and it says how many."""
    order, newest = request["order"], {name: current(policy, sources, name) for name in policy.tables}
    pinned = {line for line in own if line.at in newest[line.table].values()}
    spare = [line for line in chosen if line not in own] + [line for line in chosen if line in own and line not in pinned]
    explained, dropped = explanation(policy, read, {line.file for line in chosen}, notices, short), 0
    while spare and len(explained) + sum(len(line.shown()) + 1 for line in chosen) > LONGEST:
        chosen.remove(spare.pop(0))
        dropped += 1
    if dropped:
        notices.append(f"{dropped} more lines didn't fit in here.")
    parts = [f"What the tables mean, from {EXPLAINS}\n{explained}\n"] if explained else []
    parts.append(f"What the records have about {order}, by file and line")
    for name, spec in policy.tables.items():
        if mine := [line for line in chosen if line in own and line.table == name]:
            last_ = ", ".join(f"line {at} for {thing}" for thing, at in newest[name].items()) if spec.get("newest") else ""
            public = {how["column"] for how in spec["public"].values()}
            parts += [spec["file"] + (f" (newest by `{spec['newest']}`: {last_})" if last_ else ""), *(line.shown(public) for line in mine)]
    if empty := dict.fromkeys(spec["file"] for spec in policy.tables.values() if spec["file"] not in {line.file for line in chosen}):
        parts.append(f"Nothing about {order} in {', '.join(empty)}.")
    others = [line for line in chosen if line not in own]
    for file in dict.fromkeys(line.file for line in others):
        some = [line for line in others if line.file == file]
        parts += [file + (f", lines that aren't about {order} but share an ID with it" if some[0].table else ""), *(line.shown() for line in some)]
    parts += [f"Not in here: {notice}" for notice in notices]
    text = "\n".join(parts) + "\n"
    return text, {"lines": len(chosen), "own": len(own), "dropped": dropped, "characters": len(text)}


def explanation(policy, read, used, notices, short):
    """What the office's own description says in general and about the tables in this dossier. The short one leaves out the lists of
    columns, whose names mostly speak for themselves, and keeps what the values mean."""
    if EXPLAINS not in policy.notes:
        return ""
    first, *sections = re.split(r"(?m)^(?=## )", read(EXPLAINS).strip())
    kept = [first.strip()]
    for section in sections:
        named = set(re.findall(r"[\w-]+\.jsonl", section.partition("\n")[0]))
        if named and not named & used:
            continue
        if short:
            section = re.sub(r"(?m)^\| *(?:column|field|name)\b.*\n(?:\|.*(?:\n|$))+", "", section)
        section = re.sub(r"(?m)^\|.*\n\|[ :|-]+\|$\n", "", section)
        section = re.sub(r"(?m)^\| *(.+?) *\|$", lambda row: "- " + row[1].replace(" | ", ", "), section)
        if sum(map(len, kept)) + len(section) > EXPLAINED:
            notices.append(f"what {section.partition(chr(10))[0].strip('# ')} means.")
            continue
        kept.append(re.sub(r"\n{2,}", "\n", section.strip()))
    return "\n".join(kept)


def current(policy, sources, name):
    """The line with the newest state of each thing of this order."""
    thing = policy.tables[name].get("thing")
    try:
        return {str(row.get(thing)) if thing else at: at for at, row in sources.rows(name)}
    except Fault:
        return {}


# The two opinions: what a session is told, what it fills in, and what becomes of that.

READ = """You read the raw records of a small business about one order and fill in a form for a colleague. You never write to the customer.
The order is {order}. Today is {today}. Nothing you know is newer than that.{named}

How to read the records
- Today is {today}. Compare every date with it: what ended before today is over, and what comes later hasn't happened.
- Only the newest state of a thing counts. Earlier states, cancelled, voided, moved, replaced or refused things are history.
- A booking, a request or a reference number is an arrangement, not a handover. Something was collected or done only if a row says so.
- A request that somebody passed on and nobody has answered is open. So is anything that someone still has to decide, check, trace or reconcile, and two
  current entries that contradict each other. A time that hasn't been set yet isn't open. Neither is a place on a waiting list, or a job that only the
  customer has to do.
- Some tables are copies of another system and can lag. If the records themselves give a reason to doubt the copy for this order, such as a change by phone
  whose outcome nobody wrote down or a log that disagrees with it, the matter is open.
- Reasons, people and money don't matter.

{guide}{dossier}
{topics}
Fill in the fields in their order. First say what there is now, going by the newest row of each thing, and name every one that isn't over. Then say what is still
open about this topic, or “nothing”. Then judge every statement by itself: is
all of it true now? Then take the one that is. If more than one is, take the one that says more. If none is, or the matter is open, take `undecided`. If the
records have not a word about the topic, take `not_on_record`. Then point to the rows with the values the statement needs: the newest row of the thing itself.
Call `hand_in` once with your answer. If it comes back, correct what it says and call it again. Then stop."""


class Again(ValueError):
    """What a session has to correct before its form counts."""


def judged(room, by, topic):
    """The statements on a topic, each with its field on the form. The two sessions hear them in opposite orders."""
    names = room.policy.topics[topic]["facts"]
    return [(name, f"{topic}_2_{name}") for name in (names if by != OPINIONS[1] else names[::-1])]


def statement(room, name):
    """The maintainer's sentence, with its blanks still open."""
    return room.policy.said(name, room.request["order"], {})


def opinion_prompt(room, by, collected):
    """Everything a session gets that reads the records. Not a word from the customer. What both get alike comes first, so that the
    model has to read it only once."""
    def listed(topic):
        said = [f"- {name}: “{statement(room, name)}”" for name, _ in judged(room, by, topic)]
        return "\n".join([f"About the {topic} (“{room.policy.topics[topic]['question']}”), the statements are", *said, f"- {UNDECIDED}", f"- {SILENT}"]) + "\n"
    named = " The question names " + ", ".join(room.request["named"]) + "." if room.request["named"] else ""
    return READ.format(order=room.request["order"], today=room.request["today"], named=named, topics="\n".join(map(listed, room.request["topics"])),
                       guide="" if room.small else "The business's public guide\n" + room.config.get("guide", "").strip() + "\n\n", dossier=collected)


def offered(room, topic, role, names=None):
    """The rows of this order that can fill this role, by the name the dossier has for them. They point to a table and a line."""
    found, sources = {}, room.sources()
    for name in names or room.policy.topics[topic]["facts"]:
        for table in room.shape["topics"][topic][name].get(role, {}).get("tables", ()):
            for at, row in enumerate(rows(sources, table), 1):
                if row and belongs(sources, table, row):
                    found[f"{room.policy.tables[table]['file']}:{at}"] = {"table": table, "line": at}
    return found


def roles(room, topic):
    return list(dict.fromkeys(role for name in room.policy.topics[topic]["facts"] for role in room.policy.facts[name]["rows"]))


def opinion_form(room):
    """The fields of the form. A small model goes through them in alphabetical order, so these names have it think before it concludes."""
    fields = {}
    for topic in room.request["topics"]:
        names = room.policy.topics[topic]["facts"]
        fields[f"{topic}_0_now"] = text(f"What there is about the {topic} now. Name every one that isn't over, each with its line, its status and its dates, in a few words.")
        fields[f"{topic}_1_open"] = text(f"What is still open about the {topic}: somebody has to answer, decide, check or reconcile it, or entries "
                                         "contradict each other. “nothing” if it is settled.")
        # The same for both sessions, so that what a model has read for the first one also counts for the second.
        for name, field in judged(room, OPINIONS[0], topic):
            fields[field] = {"type": "boolean", "description": f"Is all of {name} true now?"}
        fields[f"{topic}_3_statement"] = text("The one statement that holds.", enum=[*names, UNDECIDED, SILENT])
        for role in roles(room, topic):
            blanks = dict.fromkeys(blank for name in names for blank, where in room.policy.facts[name]["blanks"].items() if where.startswith(role + "."))
            if options := offered(room, topic, role):
                fields[f"{topic}_4_{role}"] = text(f"The line that holds {', '.join(blanks) or 'the ' + role} for the statement you took. “none” if it needs no "
                                                   "row.", enum=[*options, "none"])
    return fields


SETTLED = re.compile(r"\W*(?:nothing|none|no\b|n/?a\b|not (?:open|applicable)|settled|$)", re.I)


def opinion_result(room, by, given):
    """The form that a session's answers come to. If something in them can't be right, it hears exactly what."""
    form, sources = {"by": by, "topics": {}}, room.sources()
    # Now and then a model loses an underscore in a long name, or writes a space instead.
    meant = {re.sub(r"[\W_]", "", name): value for name, value in given.items()}
    given = {name: meant.get(name.replace("_", "")) for name in opinion_form(room)}
    for topic in room.request["topics"]:
        names = room.policy.topics[topic]["facts"]
        took, still = given.get(f"{topic}_3_statement"), " ".join(str(given.get(f"{topic}_1_open") or "").split())
        if took not in (*names, UNDECIDED, SILENT):
            raise Again(f"`{topic}_3_statement` takes one of: {', '.join((*names, UNDECIDED, SILENT))}.")
        if took in names and str(given.get(dict(judged(room, by, topic))[took])).lower() != "true":
            # It judged every statement first, and this one wasn't true. Asked again, a small model just changes the judgment to fit.
            if not room.small and room.tries(by) < 2:
                raise Again(f"You took `{took}`, but you judged it as not true. Look again and make the two agree.")
            # A session that contradicts itself has settled nothing.
            took = UNDECIDED
        flagged = investigator.doubts(room, topic)
        if took in names and not SETTLED.match(still):
            if flagged:
                took = UNDECIDED
            else:
                raise Again(f"You say this is still open: “{still[:200]}”. As long as nobody has answered or settled that, take `{UNDECIDED}`. Only if it has "
                            f"nothing to do with the {topic}, write “nothing” in `{topic}_1_open`.")
        picked = {role: pointed(room, topic, took, role, given, sources) for role in room.policy.facts[took]["rows"]} if took in names else {}
        if len({json.dumps(pointer) for pointer in picked.values()}) < len(picked):
            raise Again(f"The rows for {' and '.join(picked)} can't be the same one.")
        # Two readers can't overrule a colleague who wrote that it isn't settled. Only a system can.
        form["topics"][topic] = {"conclusion": took, "open": took == UNDECIDED or bool(flagged), "rows": picked}
    return form


def pointed(room, topic, took, role, given, sources):
    """The row for one role of a statement. It has to be the newest state of its thing and have a value for every blank."""
    field, options = f"{topic}_4_{role}", offered(room, topic, role, [took])
    picked = str(given.get(field) or "")
    if not options:
        raise Again(f"No row of this order can say that: “{statement(room, took)}” So another statement is true, or `{UNDECIDED}`.")
    if picked not in options:
        if len(options) > 1:
            raise Again(f"`{took}` needs a row. `{field}` takes one of: {', '.join(options)}.")
        picked, = options
    pointer = options[picked]
    spec, row = room.policy.tables[pointer["table"]], sources.lines(pointer["table"])[pointer["line"] - 1]
    lines, thing = current(room.policy, sources, pointer["table"]), spec.get("thing")
    if thing and lines and pointer["line"] not in lines.values():
        raise Again(f"{picked} is an older state of {row.get(thing)}. The newest one is line {lines.get(str(row.get(thing)))}. What does that one say?")
    for blank, where in room.policy.facts[took]["blanks"].items():
        own, _, public = where.partition(".")
        how = spec["public"].get(public)
        if own == role and how and not re.fullmatch(how["form"], str(row.get(how["column"]))):
            raise Again(f"{picked} has no {how['column']} that fits in “{statement(room, took)}” So either another line has it or another statement is true.")
    return pointer


def told(answer):
    """The gate's answer in words. It only says what is wrong with the form itself."""
    about = f" about the {answer['topic']}" if answer.get("topic") else ""
    why = {"not_yours": "That line belongs to another order.", "not_newest": "That line isn't the newest state of this thing.", "no_such_row": "There is no such line.",
           "empty_slot": "That line has no value for a blank of this statement.", "same_row_twice": "Two different rows are needed here.",
           "condition": "That line doesn't fit this statement: another statement is true, or another line is meant.",
           "bad_pointer": "Point to a line of the tables listed."}.get(answer.get("reason"), "That line doesn't fit this statement.")
    return f"Not taken{about}. {why} Look at the records again."


# The tool a session fills in its form with, as an MCP server

def text(description, **more):
    return {"type": "string", **more, "description": description}


def tools(room, by):
    if by in notes.READERS:
        return notes.tools(room, by)
    if by == INVESTIGATOR:
        return investigator.tools(room)
    fields = opinion_form(room)
    return [{"name": "hand_in", "description": "Hand in the form about this order.",
             "inputSchema": {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}}]


def unpacked(value):
    """Tool arguments as they were meant. Some model hosts hand over an object inside them as text."""
    if isinstance(value, str) and value.lstrip()[:1] in ("[", "{"):
        with suppress(ValueError):
            # Anything after the last bracket is a slip of the model.
            return unpacked(json.JSONDecoder().raw_decode(value.strip())[0])
    return {key: unpacked(inner) for key, inner in value.items()} if isinstance(value, dict) else value


def serve(room, by):
    """Line-delimited MCP. The session has this one tool."""
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        response, params = {"jsonrpc": "2.0", "id": message["id"]}, message.get("params", {})
        if message["method"] == "initialize":
            response["result"] = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "records-room", "version": "1.0.0"}}
        elif message["method"] == "ping":
            response["result"] = {}
        elif message["method"] == "tools/list":
            response["result"] = {"tools": tools(room, by)}
        elif message["method"] == "tools/call":
            try:
                given = unpacked(params.get("arguments", {}))
                result = notes.submit(room, by, given) if by in notes.READERS else investigator.submit(room, given) if by == INVESTIGATOR else room.submit(by, given)
                response["result"] = {"content": [{"type": "text", "text": json.dumps(result)}]}
            except FAILED as exc:
                room.event("corrected", by=by, reason=str(exc)[:1000])
                response["result"] = {"isError": True, "content": [{"type": "text", "text": f"Nothing is handed in yet. {exc}"[:2000]}]}
        else:
            response["error"] = {"code": -32601, "message": "Unsupported method"}
        print(json.dumps(response, ensure_ascii=False), flush=True)


KEYS = {}


def private():
    """Take the placeholders for the keys out of this program's environment, where the investigator's shell could read them under /proc. The
    program starts over without them and gets them through a pipe, so from then on they are in its memory and nowhere else."""
    if "ROOM_KEYS" in os.environ:
        with os.fdopen(int(os.environ.pop("ROOM_KEYS"))) as pipe:
            KEYS.update(json.load(pipe))
        return
    mine = {name: value for name, value in os.environ.items() if name.endswith("_TOKEN")}
    if mine:
        out, into = os.pipe()
        os.write(into, json.dumps(mine).encode())
        os.close(into)
        os.set_inheritable(out, True)
        rest = {name: value for name, value in os.environ.items() if name not in mine}
        os.execve(sys.executable, sys.orig_argv, {**rest, "ROOM_KEYS": str(out)})


if __name__ == "__main__":
    private()
    parser = argparse.ArgumentParser()
    parser.add_argument("config", help="What the host tells this room, as JSON or as a file with it.")
    step = parser.add_mutually_exclusive_group(required=True)
    step.add_argument("--boot", action="store_true", help="Start OpenClaw. The config only has to name the model.")
    step.add_argument("--open", choices=("records", "systems"))
    step.add_argument("--collect", action="store_true")
    step.add_argument("--opinions", action="store_true")
    step.add_argument("--investigate", action="store_true")
    step.add_argument("--form", help="Serve the form tool for this session.")
    args = parser.parse_args()
    known = json.loads(args.config if args.config.lstrip().startswith("{") else Path(args.config).read_text(encoding="utf-8"))
    if args.boot:
        print(json.dumps(boot(known["model"], roles=known.get("roles") or (*OPINIONS, INVESTIGATOR))))
        sys.exit()
    here = Room(known)
    if args.form:
        serve(here, args.form)
    else:
        done = here.open(args.open) if args.open else here.collect() if args.collect else here.opinions() if args.opinions else investigator.run(here)
        print(json.dumps(done))
