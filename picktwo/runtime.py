"""Local OpenShell lifecycle for one ticket. It gets two sandboxes: the front desk talks to the customer and never sees a record, and
the records room sees the records and never hears a word from the customer."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, suppress
from functools import partial
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from threading import Lock
import time
import urllib.request
import uuid

import grpc
import yaml

from .credentials import credential
from .desk import planned
from .guard import GATEWAY, FrontGuard, Guard, RoomGuard, routes

ROOT = Path(__file__).resolve().parents[1]
# OpenClaw rejects DrvFS directories that report 0777. Keep session and review data private.
RUNS = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "pick-two"
COMPOSE = os.environ.get("PICK_TWO_COMPOSE") == "1"
DEMO = ROOT / "demo" / "truck"
# Several versions can live side by side on one computer, each with its own images.
IMAGES = os.environ.get("PICK_TWO_IMAGES") or "records-room"
IMAGE = IMAGES + ":workshop"
# The records room, with OpenClaw for the sessions that work there, and without it for a replay.
WITH_OPENCLAW, WITHOUT = IMAGES + ":openclaw", IMAGES + ":records"
OPERATOR = IMAGES + ":operator"
# The compose project of the local gateway. Set another one, with its own port and network, to run two at a time.
PROJECT = os.environ.get("PICK_TWO_PROJECT") or IMAGES + "-operator"
DOCKER = "docker.exe" if not Path("/var/run/docker.sock").exists() and shutil.which("docker.exe") else "docker"
DESK, ROOM, RESOLVER, ALONE = (f"/usr/local/lib/picktwo/{name}.py" for name in ("desk", "room", "resolver", "alone"))
# The programs as they are at the start of this one. An image has to have the same.
PROGRAMS = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (ROOT / "picktwo").glob("*.py")}
# What a sandbox calls this computer.
HERE = "host.openshell.internal"
# The model that works in the records room. It runs on this computer, and nothing it is told leaves it.
LOCAL_URL = os.environ.get("PICK_TWO_LOCAL_URL") or "http://127.0.0.1:18300/v1"
LOCAL_MODEL = os.environ.get("PICK_TWO_LOCAL_MODEL") or "nemotron-3.5-bolt-e4b"
# The investigator, and the single agent of the comparison, can have another one at the same address.
LOCAL_MODELS = {"opinions": LOCAL_MODEL, "investigator": os.environ.get("PICK_TWO_LOCAL_MODEL_INVESTIGATOR") or LOCAL_MODEL}
LOCAL_MODELS["alone"] = os.environ.get("PICK_TWO_LOCAL_MODEL_ALONE") or LOCAL_MODELS["investigator"]
# How much it can read at once, and how long an answer may get. A larger model that thinks before it answers needs more.
LOCAL_WINDOW, LOCAL_ANSWER = (int(os.environ.get("PICK_TWO_LOCAL_" + name) or usual) for name, usual in (("WINDOW", 16000), ("ANSWER", 1200)))
# What the desk may report from inside the sandbox, with the fields we use. The rest of a run's record is written out here.
REPORTS = {"tool": {}, "ticket": {}, "request": {"method": str, "path": str, "status": int}, "proposal": {}, "decision": {},
           "planned": {}, "refused": {"text": str, "reason": str}, "held": {}, "published": {"text": str, "url": str, "id": int}}


# OpenClaw keeps its sessions in a database. This writes each agent's down as plain lines: what it was told, what it did and what came back.
# An agent that ran as a process of its own is called main, and the folder around it has its name.
SESSIONS = """const { DatabaseSync } = require("node:sqlite"), fs = require("fs"), path = require("path"), zlib = require("zlib");
const [from, to, only] = process.argv.slice(1);
fs.mkdirSync(to, { recursive: true, mode: 0o700 });
for (const found of fs.existsSync(from) ? fs.globSync("**/agents/*/agent/openclaw-agent.sqlite", { cwd: from }) : []) {
  const parts = found.split(path.sep), agent = parts.at(-3) === "main" ? parts[0] : parts.at(-3);
  if (only && agent !== only) continue;
  const rows = new DatabaseSync(path.join(from, found)).prepare("select event_json as text, event_zstd as packed from transcript_events order by session_id, seq").all();
  const lines = rows.map(row => row.text ?? zlib.zstdDecompressSync(row.packed).toString());
  if (lines.length) fs.appendFileSync(path.join(to, agent + ".jsonl"), lines.join("\\n") + "\\n");
}"""


def readable(value, **fields):
    """True for an object with these fields. Any program in the sandbox could have written it."""
    return isinstance(value, dict) and all(isinstance(value.get(name), kind) for name, kind in fields.items())


def command(*args, data="", env=None, timeout=60):
    result = subprocess.run(args, text=True, input=data, capture_output=True, timeout=timeout, env=env, cwd=ROOT)
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} failed ({result.returncode}): {result.stderr[-750:]}")
    return result.stdout.strip()


def shell(*args, **kwargs):
    return command("openshell", "--gateway-endpoint", "http://" + GATEWAY, *args, **kwargs)


# How many tickets use the gateway at the moment, and what stops it again.
OPEN, ENTRANCE = {"count": 0, "stack": None}, Lock()


@contextmanager
def gateway():
    """One gateway for all tickets of this process. The first one in starts it, and the last one out stops it."""
    with ENTRANCE:
        if not OPEN["count"]:
            with ExitStack() as stack:
                start(stack)
                OPEN["stack"] = stack.pop_all()
        OPEN["count"] += 1
    try:
        yield
    finally:
        with ENTRANCE:
            OPEN["count"] -= 1
            if not OPEN["count"]:
                OPEN["stack"].close()


def at_the_end(stop):
    """Whatever else runs for all tickets stops together with the gateway."""
    OPEN["stack"].callback(stop)


def surroundings(**more):
    """What compose.yaml wants to know. Variables only reach a Windows program from WSL if they are listed."""
    env = dict(os.environ, PICK_TWO_IMAGES=IMAGES, **more)
    if DOCKER == "docker.exe":
        env["WSLENV"] = ":".join(f"{name}/w" for name in ("PICK_TWO_IMAGES", *more))
    return env


def start(stack):
    if not COMPOSE:
        if not shutil.which("openshell"):
            raise RuntimeError("Install the OpenShell 0.1.12 CLI or run docker compose run --build --rm demo.")
        inside = "Docker Desktop" in command(DOCKER, "info", "--format", "{{.OperatingSystem}}")
        if not command(DOCKER, "images", "-q", OPERATOR):
            command(DOCKER, "compose", "-p", PROJECT, "build", env=surroundings(), timeout=1200)
        # Docker Desktop keeps its containers in a virtual machine. This is the address of the computer around it.
        around = command(DOCKER, "run", "--rm", "--network", "host", "--entrypoint", "python", OPERATOR, "-c",
                         "import socket; print(socket.gethostbyname('host.docker.internal'))") if inside else ""
        # Allow access from the host only for the lifetime of this command. Use a separate
        # Docker namespace, state directory and port from any existing OpenShell gateway.
        env = surroundings(PICK_TWO_CONTROL=GATEWAY, PICK_TWO_INTERNAL="false", PICK_TWO_NET=os.environ.get("PICK_TWO_AGENT_NET", "10.204.96"),
                           **({"PICK_TWO_HOST_IP": around} if around else {}))
        compose = (DOCKER, "compose", "-p", PROJECT)

        def leave():
            # The gateway may already have stopped by itself. Then only the seal and the network are left.
            subprocess.run([DOCKER, "rm", "--force", PROJECT], capture_output=True, timeout=60)
            command(*compose, "down", "--timeout", "2", env=env)
        stack.callback(leave)
        container = command(*compose, "run", "--rm", "-d", "--name", PROJECT,
                            "--publish", GATEWAY + ":8080", "gateway", env=env, timeout=600).splitlines()[-1]
    deadline = time.monotonic() + 180
    with grpc.insecure_channel(GATEWAY) as channel:
        # On a cold machine the Docker driver pulls the supervisor and sandbox images at startup.
        while True:
            try:
                return grpc.channel_ready_future(channel).result(timeout=3)
            except grpc.FutureTimeoutError:
                gone = not COMPOSE and not command(DOCKER, "ps", "-q", "--no-trunc", "--filter", "id=" + container)
                if gone or time.monotonic() > deadline:
                    raise RuntimeError(f"The local OpenShell gateway did not start. Its log: docker compose -p {PROJECT} logs seal") from None


def listening():
    """Where the gate and the local demo listen. Outside Compose nobody but this computer and its sandboxes gets there."""
    return "0.0.0.0" if COMPOSE else "127.0.0.1"


def nearby(name):
    """Where the records room finds the model on this computer."""
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):(\d+)(/[\w/.-]*?)/?", LOCAL_URL.replace("{run}", name))
    if not match:
        raise ValueError("Set PICK_TWO_LOCAL_URL to a model that runs on this computer, such as http://127.0.0.1:18300/v1.")
    # Better to hear about it now than after the triage.
    if not answers(f"http://127.0.0.1:{match[1]}{match[2]}/models"):
        raise RuntimeError(f"No model answers on {LOCAL_URL}. Start the one that works in the records room first. "
                           "The README has the command.")
    return {"host": f"{HERE}:{int(match[1])}", "path": match[2], "name": LOCAL_MODEL, "investigator": LOCAL_MODELS["investigator"], "window": LOCAL_WINDOW, "answer": LOCAL_ANSWER}


def answers(url):
    """True if a server on this computer has something at this address. From WSL, one that runs on Windows only shows up in a container."""
    try:
        with urllib.request.urlopen(url, timeout=5):
            return True
    except OSError:
        with suppress(RuntimeError, subprocess.SubprocessError):
            command(DOCKER, "run", "--rm", "--entrypoint", "python", OPERATOR, "-c", "import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=5)",
                    url.replace("127.0.0.1", "host.docker.internal"))
            return True
    return False


def with_openclaw():
    """The image for the records room has OpenClaw in it. It takes a few minutes the first time."""
    if not COMPOSE and not command(DOCKER, "images", "-q", WITH_OPENCLAW):
        command(DOCKER, "compose", "-p", PROJECT, "--profile", "live", "build", "openclaw", env=surroundings(), timeout=1200)


def github_profile(name, ticket):
    return {"id": name, "display_name": "Pick Two", "description": "One ticket. No repository-wide read preset.",
            "category": "source_control", "inference_capable": False,
            "credentials": [{"name": "api_token", "description": "Fine-grained GitHub token",
                             "env_vars": ["GH_TOKEN"], "auth_style": "bearer",
                             "header_name": "authorization", "required": True}],
            "endpoints": [{"host": ticket.host, "port": ticket.port, "protocol": "rest",
                           "enforcement": "enforce", "rules": [{"allow": {"method": "GET", "path": ticket.docs}}]}],
            "binaries": [ticket.binary]}


def office_profile(name, variable):
    """A credential for the records or for one system. It names no address, so OpenShell hands it out nowhere until a policy ties it
    to one."""
    return {"id": name, "display_name": "Pick Two records room", "description": "Read access for one ticket.", "category": "other",
            "inference_capable": False, "endpoints": [], "binaries": [],
            "credentials": [{"name": "token", "description": "Read-only token", "env_vars": [variable], "auth_style": "bearer",
                             "header_name": "authorization", "required": True}]}


def provider(stack, location, name, profile, variable, token):
    """Leave a credential with OpenShell. The sandbox only ever sees a placeholder for it."""
    path = location / f"{name}.yaml"
    path.write_text(yaml.safe_dump(profile))
    shell("provider", "profile", "import", "--file", path)
    stack.callback(shell, "provider", "profile", "delete", name)
    shell("provider", "create", "--name", name, "--type", name, "--credential", variable, env={**os.environ, variable: token})
    stack.callback(shell, "provider", "delete", name)


def variable(service):
    """The environment variable that has the credential of this service, such as CARRIER_TOKEN."""
    return re.sub(r"\W", "_", service).upper() + "_TOKEN"


def validate(public, private, issue):
    for repo in (public, private):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_-][A-Za-z0-9._-]*", repo):
            raise ValueError("Use owner/repo, without globs.")
    if public.lower() == private.lower() or not 0 < issue < 2**31:
        raise ValueError("Use distinct repositories and a positive issue number.")


def dispose(name):
    if name not in shell("sandbox", "list", "--names").splitlines():
        return
    shell("sandbox", "delete", name)
    # DeleteSandbox acknowledges a queued deletion. Providers stay in use until it completes.
    deadline = time.monotonic() + 35
    while name in shell("sandbox", "list", "--names").splitlines():
        if time.monotonic() > deadline:
            raise TimeoutError(f"OpenShell is still removing {name}.")
        time.sleep(0.25)


def create(name, image, rules, location, providers=()):
    policy = location / f"{name}-policy.yaml"
    policy.write_text(yaml.safe_dump({"version": 1, "network_policies": rules}))
    shell("sandbox", "create", "--name", name, "--from", image, "--policy", policy, "--no-auto-providers", "--approval-mode", "manual",
          "--detach", *(flag for one in providers for flag in ("--provider", one)), timeout=150)
    settings = json.loads(shell("settings", "get", name, "--json"))["settings"]
    if settings["proposal_approval_mode"]["value"] == "auto":
        raise RuntimeError("This gateway approves every request by itself. Set proposal_approval_mode to manual first.")
    if settings["agent_policy_proposals_enabled"]["value"] != "true":
        shell("settings", "set", name, "--key", "agent_policy_proposals_enabled", "--value", "true", "--yes")


class Box:
    """One sandbox, with the guard that changes its policy."""

    def __init__(self, name, guard):
        self.name, self.guard = name, guard

    def args(self, *program):
        return ["--gateway-endpoint", "http://" + GATEWAY, "sandbox", "exec", "--no-tty", "--no-login-shell", self.name, "--", *program]

    def exec(self, *program, **kwargs):
        return command("openshell", *self.args(*program), **kwargs)

    def current(self):
        """Stop if the image has other programs in it than this checkout. The two sides check each other's work, so they have to match."""
        lines = self.exec("sh", "-c", "cd /usr/local/lib/picktwo && sha256sum *.py").splitlines()
        for digest, name in (line.split() for line in lines):
            if PROGRAMS.get(name) != digest:
                raise RuntimeError(f"The image {IMAGES} has another {name} than this folder. Build it again: docker compose --profile live build")
        return self

    def log(self, requests=0, wait=8):
        """What OpenShell decided in this sandbox. The lines arrive a moment after the requests, so wait for that many."""
        deadline = time.monotonic() + wait
        while True:
            lines = [line for line in shell("logs", self.name, "--since", "1h", "-n", "5000").splitlines()
                     if "[OCSF" in line and re.search("HTTP:|NET:OPEN|CONFIG:LOADED|DENIED", line)]
            if sum("http_event_kind:decision" in line for line in lines) >= requests or time.monotonic() >= deadline:
                return lines
            time.sleep(0.25)


class Front(Box):
    """The front desk's sandbox. It reads the issue and the guide, and in the end it posts one comment."""

    def __init__(self, name, guard, ticket):
        super().__init__(name, guard)
        self.ticket = ticket

    def mcp_args(self, role=None):
        return self.args("python3", "-u", DESK, json.dumps(dict(self.ticket.config, role=role or self.ticket.role), separators=(",", ":")))

    def desk(self, step, data="", timeout=60):
        """One step of the desk inside the sandbox, without a model."""
        return json.loads(command("openshell", *self.mcp_args(), "--" + step, data=data, timeout=timeout))

    def call(self, tool, role=None, **args):
        """Use one of the desk's tools without a model."""
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
        reply = json.loads(command("openshell", *self.mcp_args(role), data=json.dumps(message) + "\n"))["result"]
        body = reply["content"][0]["text"]
        if reply.get("isError"):
            raise RuntimeError(body)
        return json.loads(body)

    def left(self):
        """What the sessions have left in the sandbox: a plan or a receipt."""
        return {Path(name).stem for name in self.exec("sh", "-c", "ls /sandbox").split() if name.endswith(".json")}

    def plan(self, issue):
        """What the first session wants looked up, or None if it came to nothing. It is checked again here, against the issue and the
        maintainer's own files. The sandbox only delivers what OpenClaw handed in."""
        given = json.loads(self.exec("sh", "-c", "cat /sandbox/plan.json 2>/dev/null || echo null"))
        return given and dict(planned(given, self.ticket, issue), given=given)

    def evidence(self):
        events = [json.loads(line) for line in self.exec("sh", "-c", "cat /sandbox/events.jsonl 2>/dev/null || true").splitlines()]
        if not all(readable(e, event=str, at=(int, float)) and e["event"] in REPORTS and readable(e, **REPORTS[e["event"]]) for e in events):
            raise RuntimeError("The sandbox left records that Pick Two can't read.")
        return [dict(event, sandbox="front") for event in events], self.log(sum(e["event"] == "request" for e in events))


class Room(Box):
    """The records room's sandbox. Its program is room.py, and nothing it prints or keeps goes to the front desk."""

    def brief(self, config):
        """Tell the room what its job is."""
        self.exec("sh", "-c", "cat > /sandbox/room.json", data=json.dumps(config))

    def boot(self, model, roles=None):
        """Start OpenClaw in here before anybody needs it. It has nothing to read yet and no way out."""
        return json.loads(self.exec("python3", "-u", ROOM, json.dumps({"model": model, "roles": roles}), "--boot", timeout=180).splitlines()[-1])

    def step(self, name, *more, timeout=60):
        """One step inside the room. It says how it went, never what it found."""
        return self.said(ROOM, "--" + name, *more, timeout=timeout)

    def resolve(self, name, checks="", timeout=60):
        """The same for the program that takes the sessions' place in a comparison. `checks` is what this business has added to it."""
        self.exec("sh", "-c", "cat > /sandbox/checks.py", data=checks or "CHECKS = None\n")
        return self.said(RESOLVER, name, "/sandbox/checks.py", timeout=timeout)

    def said(self, program, *more, timeout):
        return json.loads(self.exec("python3", "-u", program, "/sandbox/room.json", *more, timeout=timeout).splitlines()[-1])

    def keep(self, location):
        """Take everything the room worked with into the maintainer's private record of this run."""
        location.mkdir(mode=0o700, exist_ok=True)
        self.exec("sh", "-c", "command -v node > /dev/null && node -e \"$0\" /sandbox/openclaw /sandbox/sessions 2> /dev/null || true", SESSIONS)
        packed = self.exec("sh", "-c", "tar -C /sandbox --exclude=node_modules --exclude='*cache*' --exclude=plugin-skills -cz . 2>/dev/null | base64 -w0", timeout=60)
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(packed))) as files:
            # Any program in the room could have packed this. Only plain files come out, and none outside the folder.
            files.extractall(location, [one for one in files if one.isfile() or one.isdir()], filter="data")
        (location / "openshell.log").write_text("\n".join(self.log(1, wait=2)), encoding="utf-8")


class Run:
    """Everything about one ticket: its two sandboxes, what happened in which order, and how long each step took."""

    def __init__(self):
        self.name, self.began = "pt-" + uuid.uuid4().hex[:12], time.time()
        # The records room goes by the same number.
        self.aside = self.name.replace("pt-", "rr-")
        self.location = RUNS / self.name
        self.location.mkdir(mode=0o700, parents=True)
        if self.location.stat().st_mode & 0o077:
            raise PermissionError("Pick Two needs owner-only session storage. Use a native Linux or macOS state directory.")
        self.events, self.stages, self.pool, self.front, self.room, self.entering, self.booting = [], [], None, None, None, None, None
        # What the steps of the workflow come to, for the run's record.
        self.plan = self.request = self.gate = self.review = self.posted = self.claw = self.alone = self.model = self.steps = None
        self.desk_events, self.desk_log, self.answers, self.stopped, self.last = [], [], {}, [], None
        # The marks of the notes that were there when somebody began to look this up, see notes.py.
        self.notes = None
        # Whoever wants to hear about each event as it happens.
        self.hear = lambda event: None

    def emit(self, kind, **fields):
        self.events.append({"event": kind, "at": time.time(), **fields})
        self.hear(self.events[-1])

    @contextmanager
    def stage(self, name):
        began = time.time()
        try:
            yield
        finally:
            self.stages.append({"stage": name, "at": round(began, 3), "seconds": round(time.time() - began, 3)})

    def enter(self):
        """The records room. It was created next to the front desk, so most of the wait is over by now."""
        if not self.room:
            with self.stage("wait for the room"):
                self.room = self.entering.result()
        return self.room

    def ready(self):
        """OpenClaw in the records room. It started when the room did."""
        with self.stage("wait for OpenClaw in the room"):
            return self.booting.result()

    def leave(self, *, unused=False, gate=None):
        """Empty the records room into the private record, delete it, and have its guard confirm that this very sandbox is gone."""
        room = self.enter()
        if not unused:
            with self.stage("room record"):
                try:
                    room.keep(self.location / "room")
                except (RuntimeError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
                    # The room has to go all the same.
                    self.emit("room record incomplete", error=f"{type(exc).__name__}: {exc}"[:400])
        with self.stage("room deletion"):
            dispose(room.name)
            room.guard.close(gate)


@contextmanager
def session(run, ticket, *, known=False, access=None, tokens=None, model=None, changed=None, github=False, roles=None, image=WITH_OPENCLAW):
    """The two sandboxes for one ticket, created at the same time. `ticket` is for the front desk. `access` has the addresses of the
    records and systems and is for the room, `tokens` their credentials, `model` the one that works there, and `roles` its agents. Without `access`
    there is no room. `known` says that the order's own record names the customer."""
    name, location = run.name, run.location
    with ExitStack() as stack:
        if access and image == WITH_OPENCLAW:
            with_openclaw()
        with run.stage("gateway"):
            stack.enter_context(gateway())

        def front():
            with run.stage("front sandbox"):
                if github:
                    token = credential("PICK_TWO_GITHUB_TOKEN")
                    if not token:
                        raise RuntimeError("Set a demo-only GitHub token with python3 -m picktwo.credentials.")
                    provider(credentials, location, name, github_profile(name, ticket), "GH_TOKEN", token)
                create(name, IMAGE, {"public": ticket.access("public")}, location, (name,) if github else ())
                guard = FrontGuard(name, ticket, partial(run.emit, sandbox="front"), changed=changed, known=known)
                begin(run, guard, "front")
                return Front(name, guard, ticket).current()

        def room():
            with run.stage("room sandbox"):
                create(run.aside, image, {}, location, keys(credentials, run, access, tokens))
                guard = RoomGuard(run.aside, partial(run.emit, sandbox="room"), access)
                begin(run, guard, "room")
                return Room(run.aside, guard).current()

        def boot():
            place = run.entering.result()
            with run.stage("OpenClaw in the room starts"):
                return place.boot(model, roles)
        # On the way out it goes backwards: wait for what still runs, delete both sandboxes, then their credentials.
        credentials = stack.enter_context(ExitStack())
        # Create can time out after Docker has already started a sandbox, so look for both by name.
        stack.callback(clear, [name, *([run.aside] if access else [])])
        run.pool = stack.enter_context(ThreadPoolExecutor(8))
        if access:
            run.entering = run.pool.submit(room)
            run.booting = run.pool.submit(boot) if model else None
        run.front = run.pool.submit(front).result()
        yield run


def keys(stack, run, access, tokens):
    """One stored credential for the records and one for each system. `access` hears which is which, and nobody hears the credential."""
    own = {service: f"{run.name}-{service}" for service in ("records", *access["systems"])}
    for service, name in own.items():
        provider(stack, run.location, name, office_profile(name, variable(service)), variable(service), tokens[service])
        (access["records"] if service == "records" else access["systems"][service])["provider"] = name
    return list(own.values())


@contextmanager
def single(run, rules, access, tokens):
    """One sandbox that has every permission from the start, for comparison. `rules` gets the credentials for the records and systems."""
    with ExitStack() as stack:
        with run.stage("gateway"):
            stack.enter_context(gateway())
        credentials = stack.enter_context(ExitStack())
        stack.callback(clear, [run.name])
        with run.stage("sandbox"):
            names = keys(credentials, run, access, tokens)
            create(run.name, WITH_OPENCLAW, rules(), run.location, names)
            guard = Guard(run.name, partial(run.emit, sandbox="single"))
            begin(run, guard, "single")
        yield Room(run.name, guard).current()


def begin(run, guard, sandbox):
    first = guard.loaded(guard.current().revision.version)
    run.emit("initial", sandbox=sandbox, version=first.version, loaded_at=first.loaded_time.ToJsonString(), routes=routes(first))


def clear(names):
    with ThreadPoolExecutor(2) as pool:
        for done in [pool.submit(dispose, name) for name in names]:
            done.result()
