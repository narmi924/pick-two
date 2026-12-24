"""The front desk's OpenClaw sessions for one GitHub issue: one reads it, one writes the reply, and one looks for mistakes.

They run in one OpenClaw Gateway on the maintainer's computer, which stays up from one issue to the next. The agent that reads an issue
is made for that issue, and its tools run inside the issue's own front desk sandbox. The other two have no tools at all. None of them can
see a record, or anything else that comes from the records room."""

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import suppress
import hashlib
import http.client
from http.server import ThreadingHTTPServer
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
from threading import Lock, Semaphore, Thread
import time
import urllib.error
import urllib.request

from . import prompts, runtime
from .credentials import credential
from .room import FIRST_TURN, Parrot

NVIDIA = "https://integrate.api.nvidia.com/v1"
# Where the front desk's model is and what it is called there. Any address that speaks OpenAI's API will do.
MODEL_URL = (os.environ.get("PICK_TWO_MODEL_URL") or NVIDIA).rstrip("/")
MODEL = os.environ.get("PICK_TWO_MODEL") or "nvidia/nemotron-3.5-super-vl-120b-a12b"
KEY = "NVIDIA_API_KEY" if MODEL_URL == NVIDIA else "PICK_TWO_MODEL_API_KEY"
# Each of the three can have a model of its own there. A reply gets a better look from one that hasn't written it.
MODELS = {role: os.environ.get("PICK_TWO_MODEL_" + role.upper()) or MODEL for role in ("triage", "writer", "reviewer")}
# How long Nemotron thinks. The triage goes back and forth with its tools, so it does without. Other servers refuse a request with these fields.
THOUGHTS = {"triage": {"chat_template_kwargs": {"enable_thinking": False}},
            **dict.fromkeys(("writer", "reviewer"), {"chat_template_kwargs": {"enable_thinking": True}, "reasoning_budget": 700})}
# Now and then Nemotron thinks for minutes about one weekday. The second attempt at the same task does without. Another server can have a model of
# its own for that. The agents for it carry the same names with this behind them.
QUICK, PLAIN, NO_THOUGHTS = "-quick", os.environ.get("PICK_TWO_MODEL_QUICK"), {"chat_template_kwargs": {"enable_thinking": False}}
# How many sessions work at the same time. NVIDIA's free endpoint turns requests away when too many come at once.
SIDE_BY_SIDE = int(os.environ.get("PICK_TWO_WRITERS") or 4)
# After so many seconds without an answer another session starts on the same task. The first to finish counts.
PATIENCE = float(os.environ.get("PICK_TWO_PATIENCE") or 40)
# Somebody else looks at a reply so many times at most, and it is corrected in between.
LOOKS = 2
UNREAD = {"kind": "unread", "quote": "", "why": "No session gave a readable answer.", "fix": ""}


def check_model():
    if not shutil.which("openclaw"):
        raise RuntimeError("Install OpenClaw for model runs.")
    key = credential(KEY)
    if not key and MODEL_URL == NVIDIA:
        raise RuntimeError(f"Set {KEY} or run python3 -m picktwo.credentials.")
    return key


def settings(state, port, token):
    """The Gateway with its two agents that have no tools. The third one comes and goes with its issue."""
    off, key = {"enabled": False}, {"apiKey": "${%s}" % KEY} if credential(KEY) else {"auth": "none"}
    models = [{"id": name, "name": name, "reasoning": False, "contextWindow": 128000, "maxTokens": 8000} for name in dict.fromkeys([*MODELS.values(), *([PLAIN] if PLAIN else [])])]
    return {
        "gateway": {"mode": "local", "bind": "loopback", "port": port, "auth": {"mode": "token", "token": token},
                    "http": {"endpoints": {"chatCompletions": {"enabled": True}}}},
        "agents": {"ownership": "explicit",
                   "defaults": {"workspace": str(state / "workspace"), "skipBootstrap": True, "model": {"primary": "desk/" + MODEL}, "thinkingDefault": "off",
                                "contextInjection": "never", "maxConcurrent": 16},
                   "entries": {role + how: entry(role, {"deny": ["*"]}, quick=bool(how)) for role in ("writer", "reviewer") for how in ("", QUICK)}},
        "models": {"providers": {"desk": {"baseUrl": MODEL_URL, "api": "openai-completions", **key, "models": models}}},
        "memory": {"search": off},
        "plugins": {"allow": []},
        "tools": {"toolSearch": False, "elevated": off, "web": {"search": off, "fetch": off}},
        "update": {"checkOnStart": False},
        "mcp": {"servers": {}},
    }


def entry(role, tools, quick=False):
    """One agent: its model, how long that thinks, and its tools."""
    thoughts = {"extra_body": NO_THOUGHTS if quick else THOUGHTS[role]} if MODEL_URL == NVIDIA else {}
    return {"skills": [], "tools": tools, "model": {"primary": "desk/" + (quick and PLAIN or MODELS[role])}, "params": {"maxTokens": 8000, **thoughts}}


class Gateway:
    """OpenClaw on this computer, for all issues of this process. It takes about half a minute to start, so nobody wants that for each one."""

    def __init__(self):
        key, self.token = check_model(), secrets.token_urlsafe(32)
        self.state, self.lock, self.places, self.done = runtime.RUNS / ("openclaw-" + secrets.token_hex(4)), Lock(), Semaphore(SIDE_BY_SIDE), set()
        (self.state / "workspace").mkdir(mode=0o700, parents=True)
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url, self.config = f"http://127.0.0.1:{port}/v1/", settings(self.state, port, self.token)
        parrot = ThreadingHTTPServer(("127.0.0.1", 0), Parrot)
        Thread(target=parrot.serve_forever, daemon=True).start()
        self.config["models"]["providers"][FIRST_TURN] = {
            "baseUrl": f"http://127.0.0.1:{parrot.server_port}/v1", "api": "openai-completions", "auth": "none", "models": [
                {"id": "parrot", "name": "parrot", "reasoning": False, "contextWindow": 16000, "maxTokens": 100}]}
        self.config["agents"]["entries"][FIRST_TURN] = {"skills": [], "tools": {"deny": ["*"]}, "model": {"primary": FIRST_TURN + "/parrot"}}
        self.write()
        env = {name: os.environ[name] for name in ("HOME", "USER", "PATH", "LANG", "TERM") if name in os.environ}
        # OpenClaw's own settings for a Gateway that another program starts and stops.
        env.update(OPENCLAW_STATE_DIR=str(self.state), OPENCLAW_CONFIG_PATH=str(self.state / "openclaw.json"), NO_COLOR="1", OPENCLAW_NO_BANNER="1",
                   OPENCLAW_DISABLE_BONJOUR="1", OPENCLAW_EXEC_SHELL_SNAPSHOT="0", OPENCLAW_NO_RESPAWN="1", OPENCLAW_SKIP_CHANNELS="1",
                   OPENCLAW_NO_AUTO_UPDATE="1", OPENCLAW_OFFLINE="1", **({KEY: key} if key else {}))
        with (self.state / "gateway.log").open("w") as log:
            self.process = subprocess.Popen(["openclaw", "gateway", "run"], cwd=self.state, env=env, stdout=log, stderr=log,
                                            stdin=subprocess.DEVNULL, start_new_session=True)
        deadline = time.monotonic() + 120
        while True:
            try:
                self.send("models", timeout=20)
                break
            except (OSError, http.client.HTTPException) as exc:
                if self.process.poll() is not None or time.monotonic() > deadline:
                    self.stop()
                    raise RuntimeError(f"OpenClaw's Gateway did not start. Its log: {self.state / 'gateway.log'}") from exc
                time.sleep(0.2)
        with suppress(OSError, http.client.HTTPException):
            # The first turn loads most of OpenClaw. This one needs no model, and the triage doesn't have to wait for it.
            self.send("chat/completions", {"model": "openclaw/" + FIRST_TURN, "messages": [{"role": "user", "content": "Hello."}]}, timeout=60)
        parrot.shutdown()

    def stop(self):
        with suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGTERM)
        try:
            self.process.wait(15)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)

    def write(self):
        """OpenClaw watches this file and takes a change without a restart."""
        part = self.state / "openclaw.part"
        part.touch(mode=0o600)
        part.write_text(json.dumps(self.config, indent=2))
        part.replace(self.state / "openclaw.json")

    def welcome(self, name, command, args, tools):
        """An agent for one issue. It has the tools of that issue's sandbox and nothing else. The agents of finished issues go at the same time."""
        with self.lock:
            agents, servers = self.config["agents"]["entries"], self.config["mcp"]["servers"]
            for old in self.done:
                servers.pop(old, None)
                agents.pop(old, None)
            self.done.clear()
            servers[name] = {"command": command, "args": args, "transport": "stdio", "requestTimeoutMs": 55000}
            agents[name] = entry("triage", {"allow": [f"{name}__{tool}" for tool in tools]})
            self.write()
        deadline = time.monotonic() + 40
        while "openclaw/" + name not in [agent["id"] for agent in self.send("models", timeout=20)["data"]]:
            if time.monotonic() > deadline:
                raise RuntimeError(f"OpenClaw did not take the agent for this issue. Its log: {self.state / 'gateway.log'}")
            time.sleep(0.1)

    def farewell(self, name):
        with self.lock:
            self.done.add(name)

    def send(self, path, body=None, timeout=280):
        request = urllib.request.Request(self.url + path, body and json.dumps(body).encode(), {
            "Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return json.loads(reply.read())


STARTED, DOOR = {}, Lock()


def gateway():
    """The Gateway of this process. The first issue starts it, and it stops together with OpenShell's gateway."""
    with DOOR:
        if "it" not in STARTED or STARTED["it"].process.poll() is not None:
            STARTED["it"] = Gateway()
            runtime.at_the_end(leave)
        return STARTED["it"]


def warm():
    """Start it while the sandboxes are still on their way. If that fails, whoever needs it hears why."""
    def go():
        with suppress(Exception):
            gateway()
    Thread(target=go, daemon=True).start()


def leave():
    with DOOR:
        STARTED.pop("it").stop()


def tidy(text):
    """A session's text on one line, with ordinary spaces and hyphens."""
    return " ".join(text.translate({0x2011: "-", 0x202f: " ", 0xa0: " ", 0x2019: "'"}).split()).strip("\"“” ")


class OpenClaw:
    """The sessions of one issue. They start over the Gateway's HTTP API, which runs them like any other OpenClaw turn."""

    def __init__(self, run):
        self.run, self.agents, self.lock, self.names = run, [], Lock(), {}

    def __enter__(self):
        with self.run.stage("wait for OpenClaw"):
            self.gateway = gateway()
            self.gateway.welcome(self.run.name, shutil.which("openshell"), self.run.front.mcp_args(), ("read_issue", "hand_in"))
        return self

    def __exit__(self, *_):
        self.gateway.farewell(self.run.name)
        # What the others were told and what they said is in the run's record already. They have no tools.
        subprocess.run(["node", "-e", runtime.SESSIONS, str(self.gateway.state), str(self.run.location / "sessions"), self.run.name], capture_output=True)

    def turn(self, role, text, session):
        """One turn of an agent. A session goes on when it is named again. A hiccup of the model host gets another try."""
        for pause in (1, 2, 4, 8, 0):
            began = time.monotonic()
            try:
                with self.gateway.places:
                    return self.gateway.send("chat/completions", {"model": "openclaw/" + role.replace("triage", self.run.name),
                                                                  "user": f"{self.run.name}-{session}", "messages": [{"role": "user", "content": text}]})
            except urllib.error.HTTPError as exc:
                # A quick refusal passes. A session that ran into its limit would only do it again.
                if not pause or exc.code not in (429, 500, 502, 503) or time.monotonic() - began > 20:
                    raise RuntimeError(f"OpenClaw stopped with HTTP {exc.code}. {exc.read().decode(errors='replace')[:400]}") from None
            except (OSError, http.client.HTTPException) as exc:
                raise RuntimeError(f"OpenClaw gave no answer: {exc}") from None
            time.sleep(pause)

    def first(self, role, text, session, before=""):
        """The same turn in one session, or in up to three if they take too long or fail. Returns the first that finished, with its name and its agent. The
        later ones are new sessions that don't think first. `before` is what they have to know of a conversation that is already under way."""
        running, names, plain = set(), {}, role if role == "triage" or role.endswith(QUICK) else role + QUICK
        for number in (1, 2, 3):
            name, future = session if number == 1 else f"{session}-{number}", Future()
            whose, task = (role, text) if number == 1 else (plain, before + text)

            def go(future=future, name=name, whose=whose, task=task):
                try:
                    future.set_result(self.turn(whose, task, name))
                except Exception as exc:
                    future.set_exception(exc)
            Thread(target=go, daemon=True).start()
            running.add(future)
            names[future] = name, whose
            # The first session looks things up in the sandbox on the way, so it gets more time.
            deadline = time.monotonic() + PATIENCE * (1.5 if role == "triage" else 1)
            while running and time.monotonic() < deadline:
                done, running = wait(running, timeout=max(0, deadline - time.monotonic()), return_when=FIRST_COMPLETED)
                for future in done:
                    if not future.exception():
                        return *names[future], future.result()
        for future in list(running):
            with suppress(Exception):
                return *names[future], future.result(timeout=PATIENCE)
        raise RuntimeError("Three sessions in a row did not finish.")

    def say(self, role, text, session, **more):
        """One turn of a session, and what it says. It goes into the run's record."""
        started = time.time()
        # A conversation goes on in its own session, with the agent that it began with.
        known, whose = self.names.get(session, (None, role))
        with self.lock:
            before = "".join(f"{one['heard']}\n\nYou answered:\n{one['said']}\n\n" for one in self.agents if known and one["session"] == known)
        if role == "triage" and known:
            # Its tools remember what it has done, so nobody else can go on with that.
            name, answer = known, self.turn(role, text, known)
        else:
            name, whose, answer = self.first(whose, text, known or session, before)
        self.names[session] = name, whose
        said, usage = answer["choices"][0]["message"].get("content") or "", answer.get("usage") or {}
        with self.lock:
            # A new session in the place of one that didn't finish has been told the whole conversation.
            heard = before + text if known and name != known else text
            self.agents.append({"role": role, "session": name, "model": whose.endswith(QUICK) and PLAIN or MODELS[role], **({"quick": True} if whose.endswith(QUICK) else {}), "at": round(started, 2), "seconds": round(time.time() - started, 2),
                                "heard": heard, "said": said, "usage": {name: usage.get(name) or 0 for name in ("prompt_tokens", "completion_tokens")}, **more})
        return said

    def work(self, role, text, done):
        """A session that works with the desk's tools inside the sandbox. If it stops without a result, it hears about it."""
        for _ in range(3):
            self.say(role, text, role)
            if done():
                return
            text = "Nothing is saved yet. Your last call was turned down, or you never made one. Look at what the tool said and call one again."

    def reply(self, told, guide, private, check, known=""):
        """One session writes the reply, and each sentence names the words it rests on. Another session can strike a sentence out or send it back. It can
        add nothing. `check` finds what code can tell about a text, and `known` is what the gate released.

        Returns the text and the review. A text only goes out with a review that has nothing against exactly these sentences."""
        source = "\n".join((told, guide, private))

        def handed_in(text):
            """The sentences that have a ground and that the checks don't object to."""
            nonlocal struck
            rows, groundless = prompts.sentences(tidy(text), source)
            struck += [{"quote": row["says"], "why": "Nothing shows this."} for row in groundless]
            fine = []
            for row in rows:
                faults = [flaw["why"] for flaw in check(row["says"]) if flaw["quote"]]
                struck += [{"quote": row["says"], "why": faults[0]}] if faults else []
                fine += [] if faults else [row]
            return fine

        def tells(rows):
            """True if something in there answers from what is known about the order."""
            return not known or any(prompts.loose(words) in prompts.loose(known) for row in rows for words in row["rests_on"])
        struck, rows, against = [], [], []
        with self.run.stage("write"):
            for name in ("writer", "writer-again"):
                with suppress(ValueError, KeyError, TypeError, AttributeError):
                    rows = handed_in(self.say("writer", prompts.write(guide, private, told), name))
                if rows and tells(rows):
                    break
        for look in range(1, LOOKS + 1):
            if not rows:
                break
            with self.run.stage("review"):
                said = self.look_at(rows, told, guide, look)
            if said is None:
                against = [UNREAD]
                break
            wrong = {n: why for n, (what, why) in said.items() if what == "wrong" and n <= len(rows)}
            left = [row for n, row in enumerate(rows, 1) if n not in said]
            idle = [row for n, row in enumerate(rows, 1) if n in said and n not in wrong]
            # An idle sentence just goes, unless it is the only one that says how things stand.
            left = left if tells(left) else [row for n, row in enumerate(rows, 1) if n not in wrong]
            struck += [{"quote": row["says"], "why": "They didn't ask, and it changes nothing for them."} for row in idle if row not in left]
            against = [{"kind": "wrong", "quote": rows[n - 1]["says"], "why": why, "fix": ""} for n, why in wrong.items()]
            if not wrong:
                rows = left
                break
            if look == LOOKS:
                # What is still wrong goes as well. If nothing is left that answers them, the maintainer decides.
                if left and tells(left):
                    struck, rows, against = struck + against, left, []
                break
            with self.run.stage("revise"), suppress(ValueError, KeyError, TypeError, AttributeError):
                rows = handed_in(self.say("writer", prompts.revise(against), name)) or left
        text = " ".join(row["says"] for row in rows)
        against += [flaw for flaw in check(text) if not flaw["quote"]] if rows else [UNREAD]
        verdict = {"passed": not against, "sha256": hashlib.sha256(text.encode()).hexdigest(), "problems": against}
        self.run.emit("reviewed", text=text, **verdict)
        return text, {**verdict, "sentences": rows, "struck": [{"quote": one["quote"], "why": one["why"]} for one in struck]}

    def look_at(self, rows, told, guide, look):
        """What a session that hasn't written the reply objects to, by the number of the sentence. None if nobody could be understood."""
        for again in ("", "-again"):
            with suppress(ValueError, KeyError, TypeError, AttributeError):
                return prompts.objections(self.say("reviewer", prompts.review(guide, told, rows), f"reviewer-{look}{again}"), f"{told}\n{guide}")
        return None
