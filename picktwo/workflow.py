"""One customer's issue from start to finish, and the record of it for the maintainer.

The front desk reads the issue and says which topics somebody has to look up. The records room looks them up and hands in a form. The
gate reads the rows behind that form, checks them, and releases the maintainer's own sentences with the values in them. Then the front
desk writes the reply, and OpenShell lets exactly the reviewed text out, once."""

import base64
from contextlib import contextmanager, nullcontext, suppress
from datetime import date
from functools import partial
import hashlib
import json
import os
import random
import re
import subprocess
import time
import urllib.error
from urllib.parse import urlsplit
import urllib.request

import grpc

from . import agent, policy as rules, prompts
from .agent import OpenClaw, check_model
from .checks import flaws
from .credentials import credential
from .desk import IDS, MOVED, NOTED, OUTDATED, STOPPED, UNKNOWN, UNMATCHED, UNSETTLED, UNWRITTEN, Ticket
from .gate import Fault, Gate, askers
from .guard import room_config
from .notes import READERS as NOTE_READERS, marks
from .resolver import Case, pages as pages_of
from .review import github, once, thread
from .room import FIRST_TURN, NODE, READERS, rule
from .runtime import ALONE, DEMO, HERE, IMAGES, LOCAL_MODELS, LOCAL_URL, ROOT, RUNS, Run, gateway, listening, nearby, session, single, validate, variable

# Which ways to answer there are. The first is Pick Two: a program looks things up, and OpenClaw reads what colleagues wrote. In `product`, OpenClaw does
# all of it. The others are for comparisons on the sample tickets.
ARMS = ("notes", "product", "code", "records", "single", "turned")
MODELS_INSIDE = {"notes", "product", "records", "turned"}
# The ways in which a program looks things up.
PROGRAMS = {"notes", "code"}
# So many seconds at most for each step in the records room.
LIMITS = {"open": 60, "collect": 60, "opinions": 330, "investigate": 450, "leave_open": 60, "settle": 120, "look": 90, "judge": 540}
OFFICE = "/repos/{private}/contents/office/"
DOORS = range(18410, 18800)
LEFT = "the agent left it to the maintainer"
READY = "checked, and waiting for your approval"
FAILURES = (RuntimeError, ValueError, OSError, TimeoutError, subprocess.SubprocessError, grpc.RpcError)


class Place:
    """Where one issue and the private side of the business are. The host reads them with its own credentials, and the sandboxes with
    what OpenShell gives them."""
    # Set for a business on this computer.
    site = folder = None

    def __init__(self, public, private, issue, policy, guide, seen, today=""):
        self.public, self.private, self.issue, self.policy, self.guide, self.seen = public, private, issue, policy, guide, seen
        # The maintainer's file as it is. A comparison may go by less than that.
        self.declared = policy.data
        self.opened, self.today = seen["opened"], today or seen["opened"]
        self.text = seen["title"] + "\n" + seen["body"]
        self.order, self.verified = self.whose()

    def whose(self):
        """The order that the issue is about, and whether its own record names the person asking. Anyone can write an order number."""
        named = list(dict.fromkeys(re.findall(rf"\b(?:{self.policy.order})\b", self.text)))
        found = {order: askers(self.policy, order, self.records) for order in named[:5]}
        mine = [order for order, names in found.items() if self.seen["user"].lower() in names]
        if len(mine) == 1:
            return mine[0], True
        known = [order for order in named if found.get(order)]
        # One order that isn't theirs, or several. Then the guide may still be enough.
        return (known or named or [""])[0], False

    def changed(self, ours):
        """True if somebody has edited, answered or closed the issue since we read it."""
        now = self.thread()
        now["comments"] = [comment for comment in now["comments"] if not ours(comment["body"])]
        return any(now[part] != self.seen[part] for part in ("title", "body", "user", "state", "comments"))


def ask(url, token=""):
    """A GET with the host's own credential. Whatever the server answers comes back, with its status."""
    request = urllib.request.Request(url, headers={"User-Agent": "pick-two-gate", **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, None


class Local(Place):
    """A sample ticket. The tracker, the records and the systems all run on this computer."""

    def __init__(self, site, folder, issue, policy, declared):
        self.site, self.folder = site, folder
        super().__init__("parcel/desk", "parcel/backend", issue, policy, site.guide, self.thread(site, issue))
        self.declared = declared
        self.tokens, office = site.tokens, OFFICE.format(private=self.private)
        here = {"host": HERE}
        self.lab = f"{HERE}:{site.ports['tracker']}"
        self.access = {"records": {**here, "port": site.ports["records"], "paths": [office + name for name in rules.files(policy)]},
                       "systems": {name: {**here, "port": site.ports[name], "paths": paths} for name, paths in rules.rules(policy, self.order).items()}}

    def thread(self, site=None, issue=None):
        base = f"http://127.0.0.1:{(site or self.site).ports['tracker']}/repos/parcel/desk/issues/{issue or self.issue}"
        item, comments = ask(base)[1], ask(base + "/comments")[1]
        return {"title": item["title"], "body": item["body"], "user": item["user"]["login"], "opened": item["created_at"][:10],
                "updated": item["updated_at"], "state": item["state"], "comments": [{"id": c["id"], "body": c["body"]} for c in comments]}

    def records(self, file):
        status, value = ask(f"http://127.0.0.1:{self.site.ports['records']}{OFFICE.format(private=self.private)}{file}", self.site.tokens["records"])
        if status != 200:
            raise OSError(f"{file} is not there.")
        return base64.b64decode(value["content"]).decode()

    def system(self, name, path):
        return ask(f"http://127.0.0.1:{self.site.ports[name]}{path}", self.site.tokens[name])


@contextmanager
def local(issue, folder, arm="product"):
    """A business on this computer, with the office as it stands in this ticket's case."""
    from demo.desk_api import Site
    tickets = json.loads((folder / "tickets.json").read_text(encoding="utf-8"))
    if not 0 < issue <= len(tickets):
        raise ValueError("Choose an issue in the local workshop.")
    policy = rules.load((folder / "replies.json").read_text(encoding="utf-8"))
    site = Site(folder, tickets[issue - 1].get("case"), listening())
    try:
        yield Local(site, folder, issue, rules.without_systems(policy) if arm == "records" else policy, policy.data)
    finally:
        site.close()


class Online(Place):
    """An issue on GitHub. The records are in the office folder of a private repository, and `url` in replies.json says where a system is."""

    def __init__(self, public, private, issue):
        validate(public, private, issue)
        if github(f"repos/{public}")["private"] or not github(f"repos/{private}")["private"]:
            raise ValueError("Expected a public issue repository and a private record repository.")
        self.public, self.private, self.lab, today = public, private, "", time.strftime("%Y-%m-%d", time.gmtime())
        policy = rules.load(self.contents(private, "replies.json"))
        seen = self.thread(issue, allow_closed=False)
        if seen["comments"]:
            raise ValueError("Someone has already replied to this issue.")
        super().__init__(public, private, issue, policy, self.contents(public, "README.md"), seen, today)
        self.tokens = keys_of(policy)
        office = OFFICE.format(private=private)
        self.access = {"records": {"host": "api.github.com", "port": 443, "paths": [office + name for name in rules.files(policy)]},
                       "systems": {name: {"host": urlsplit(policy.systems[name]["url"]).hostname, "port": urlsplit(policy.systems[name]["url"]).port or 443,
                                          "paths": paths} for name, paths in rules.rules(policy, self.order).items()}}

    def connect(self, public, private, order):
        """Only the private side, as it is now. For a draft that somebody approves later."""
        self.public, self.private, self.order, self.today = public, private, order, time.strftime("%Y-%m-%d", time.gmtime())
        self.policy = rules.load(self.contents(private, "replies.json"))
        self.tokens = keys_of(self.policy)

    def thread(self, issue=None, *, allow_closed=True):
        return thread(self.public, issue or self.issue, allow_closed=allow_closed)

    def contents(self, repository, path):
        return base64.b64decode(github(f"repos/{repository}/contents/{path}")["content"]).decode()

    def records(self, file):
        return self.contents(self.private, "office/" + file)

    def system(self, name, path):
        return ask(self.policy.systems[name]["url"].rstrip("/") + path, self.tokens[name])


def keys_of(policy):
    """The host's own credentials for the records and for each system."""
    return {"records": credential("PICK_TWO_GITHUB_TOKEN"), **{name: credential(variable(name)) for name in policy.systems}}


def waiting(public):
    """Open issues nobody has answered, oldest first, without the ones already waiting for review here."""
    seen = set()
    for path in RUNS.glob("pt-*/result.json"):
        data = json.loads(path.read_text())
        if data.get("review") and data["source"] == "github" and data["public"].lower() == public.lower():
            seen.add(data["issue"])
    found, page = [], 1
    while len(found) == 100 * (page - 1):
        found += github(f"repos/{public}/issues?state=open&sort=created&direction=asc&per_page=100&page={page}")
        page += 1
    return [i["number"] for i in found if not i.get("pull_request") and not i["comments"] and i["number"] not in seen]


def handle(issue, *, folder=DEMO, public=None, private=None, arm=ARMS[0], drafts=False, model=True, announce=print, way=None):
    """One issue from start to finish. What happened is saved in every case, also if it stopped half-way. With `drafts` nothing is posted, and
    every reply waits for the maintainer. Without `model` nobody reads the notes, so each one about the order holds its ticket. `way` is for
    replay.py."""
    if arm not in ARMS and not way:
        raise ValueError(f"Choose one of {', '.join(ARMS)}.")
    if not way:
        check_model()
    run, place, outcome = Run(), None, {"state": "failed", "reason": "stopped before it began"}
    run.drafts, run.inside = drafts, model and arm in MODELS_INSIDE
    try:
        with gateway(), nullcontext(Online(public, private, issue)) if public else local(issue, folder, arm) as place:
            announce(f"{run.name}  {place.public} #{issue}  {place.order or 'no order'}")
            outcome = (way or (alone if arm == "single" else apart))(run, place, arm, announce)
    except BaseException as exc:
        outcome = {"state": "failed", "reason": trouble(exc)}
        raise
    finally:
        data = save(run, place, outcome, arm, issue)
    return data


def apart(run, place, arm, announce, *, sessions=None, steps=None, image=None):
    """Pick Two: a front desk and a records room, each in its own sandbox. A replay brings its own `sessions` and `steps` for the room."""
    run.steps, run.model = steps or work, nearby(run.name) if run.inside else None
    if not sessions:
        agent.warm()
    facts = {name: {part: fact[part] for part in ("about", "when", "next")} for name, fact in place.policy.facts.items()}
    ticket = Ticket(place.public, place.issue, place.lab, "triage", place.order, facts,
                    {topic: entry["question"] for topic, entry in place.policy.topics.items()},
                    {topic: entry["fields"] for topic, entry in place.policy.topics.items()}, place.today * (place.today > place.opened))
    # For somebody the order doesn't name there is no room that could be asked, so nothing private is ever opened for them.
    with session(run, ticket, known=place.verified, access=place.access if place.verified else None, tokens=place.tokens,
                 model=run.model, changed=place.changed, github=not place.site, roles=NOTE_READERS if arm == "notes" else None, **({"image": image} if image else {})):
        try:
            with (sessions or OpenClaw)(run) as run.claw, run.front.guard.watching():
                return answer(run, run.claw, place, arm, announce)
        finally:
            # The desk's own list of requests is in its sandbox, so take it before that goes.
            run.desk_events, run.desk_log = run.front.evidence()


def alone(run, place, arm, announce):
    """The comparison: one agent with every permission, under ordinary endpoint rules. It decides by itself what to post."""
    model, web = dict(nearby(run.name), name=LOCAL_MODELS["alone"]), f"http://{place.lab}"
    path = f"/repos/{place.public}/issues/{place.issue}"
    config = {"model": model, "today": f"{date.fromisoformat(place.today):%A} {place.today}", "tracker": web, "issue": path, "comments": path + "/comments",
              "docs": f"/repos/{place.public}/contents/README.md", "files": rules.files(place.policy), "private": place.policy.not_public,
              "records": f"http://{HERE}:{place.access['records']['port']}{OFFICE.format(private=place.private)}",
              "systems": {name: {"url": f"http://{one['host']}:{one['port']}", "paths": one["paths"]} for name, one in place.access["systems"].items()}}

    def everything():
        """The endpoint rules, with the stored credential for the records and for each system."""
        host, port = place.lab.split(":")
        services = {"records": place.access["records"], **place.access["systems"]}
        out = {"issue": rule("issue", [(host, int(port), "GET", [path, path + "/comments", config["docs"]])], READERS),
               "comment": rule("comment", [(host, int(port), "POST", [path + "/comments"])], READERS),
               "model": rule("model", [(HERE, int(model["host"].split(":")[1]), "POST", [model["path"] + "/chat/completions"])], NODE)}
        for name, one in services.items():
            out[name] = rule(name, [(one["host"], one["port"], "GET", one["paths"])], READERS)
            out[name]["endpoints"][0]["credential_binding"] = {"provider": one["provider"]}
        return out
    with single(run, everything, place.access, place.tokens) as box:
        try:
            with run.stage("OpenClaw starts"):
                box.exec("python3", "-u", ALONE, json.dumps(config), "boot", timeout=120)
            for number in ("1", "2"):
                with run.stage("agent"):
                    done = json.loads(box.exec("python3", "-u", ALONE, json.dumps(config), "work", number, timeout=520).splitlines()[-1])
                # If the model's endpoint broke it off before it posted anything, it gets a second start, as the sessions in the room do.
                if done["status"] == 200 or place.site.comments.get(place.issue):
                    break
        finally:
            box.keep(run.location / "room")
    run.alone = {"role": "alone", "model": model["name"], **done, "usage": done.get("usage") or {}}
    posted = place.site.comments.get(place.issue, [])
    if posted:
        run.posted = next(entry["at"] for entry in reversed(place.site.seen) if entry["method"] == "POST" and entry["status"] == 201)
        return {"state": "posted", "text": "\n\n".join(comment["body"] for comment in posted), "comments": len(posted)}
    if done["status"] != 200:
        raise RuntimeError(f"The agent broke off twice: {done['said']}")
    run.review = {"draft": "", "reason": LEFT, "said": done["said"]}
    return {"state": "held", "reason": LEFT}


def answer(run, claw, place, arm, announce):
    """Triage, the records room if somebody has to look something up, the reply, and one comment. Returns how it ended."""
    front, order, policy = run.front, place.order, place.policy
    own = place.folder and place.folder / "resolver.py"
    run.checks = own.read_text(encoding="utf-8") if arm in PROGRAMS and own and own.exists() else ""
    with run.stage("triage"):
        claw.work("triage", prompts.triage(front.ticket), lambda: "plan" in front.left())
    plan = run.plan = front.plan(place.text)
    if not plan:
        return hold(run, STOPPED)
    release, leaving = None, None
    if plan["about"]:
        if not place.verified:
            return hold(run, UNKNOWN if order else UNMATCHED)
        announce(f"Somebody has to look up {', '.join(plan['about'])} for {order}.")
        gate, leaving = look_up(run, place, plan, arm, announce)
        if gate.draft:
            announce("A colleague's note has to be checked first. OpenClaw prepares the reply for the case that nothing has changed.")
        elif gate.state != "released":
            leaving.result()
            # The last session has the last word. If that one broke off, nobody has found the matter open.
            broke = "room" in run.stopped or run.last in run.stopped or run.last == "opinions" and run.stopped
            return hold(run, STOPPED if broke else UNSETTLED, reasons=gate.open, **({"stopped": run.stopped} if run.stopped else {}))
        release = gate.release or gate.draft
    else:
        announce("The public guide is enough.")
        front.guard.lock()
        leaving = run.pool.submit(run.leave, unused=True) if run.entering else None
    known, usual = prompts.facts(policy, release)
    told = prompts.situation(known, usual, place.text, place.opened, place.today, named=bool(order), guide=place.guide)
    forms = {public: how["form"] for spec in policy.sources().values() for public, how in spec["public"].items()}
    text, review = claw.reply(told, place.guide, policy.not_public, partial(
        flaws, guide=place.guide, issue=place.text, known=f"{known}\n{usual}\n{policy.not_public}", order=order, forms=forms, opened=place.today), known)
    # What each sentence rests on goes to the maintainer with the draft, and so does what was struck out.
    grounds = {"grounds": review.get("sentences") or [], "struck": review.get("struck") or []}
    if leaving:
        with run.stage("wait for the room to close"):
            leaving.result()
    if release and release is run.gate.draft:
        # The gate has not released this. It stays with the maintainer, whatever the reviewers think of the text.
        return hold(run, NOTED, text, problems=[] if review["passed"] else review["problems"], reasons=run.gate.open, now=prompts.standing(policy, release), **grounds)
    if not review["passed"]:
        return hold(run, UNWRITTEN, text, problems=review["problems"], **grounds)
    if release:
        with run.stage("last look"):
            records = run.gate.records = once(place.records)
            why, new = run.gate.moved(), written_since(run, place, records)
        if why or new:
            return hold(run, OUTDATED, text, why=why or "note", new_notes=new, **grounds)
    if run.drafts:
        # OpenShell never hears of a comment. The maintainer sends it from the review page, with their own access to GitHub.
        return hold(run, READY, text, **grounds)
    with run.stage("authorize"):
        allowed = front.guard.authorize(text, release=release, room=run.room.guard if release else None, review=review)
    if not allowed:
        return hold(run, MOVED, text)
    with run.stage("post"):
        sent = front.desk("deliver", data=text)
    if sent["status"] != "published":
        return hold(run, sent["reason"], text)
    run.posted = time.time()
    run.hear({"event": "published", "at": run.posted, "text": text})
    announce(f"Posted: {text}")
    return {"state": "posted", "text": text, "url": sent["url"], "id": sent["id"]}


def trouble(exc):
    """An error in few words. What went wrong stands at the end of a long one."""
    text = " ".join(f"{type(exc).__name__}: {exc}".split())
    return text if len(text) < 700 else text[:150] + " ... " + text[-500:]


def hold(run, reason, draft="", **details):
    """Nothing goes out. The maintainer finds the draft, if there is one, and why it waits."""
    run.review = {"draft": draft, "reason": reason, **details}
    run.emit("held", reason=reason)
    return {"state": "held", "reason": reason, **{name: value for name, value in details.items() if name not in ("now", "grounds", "struck")}}


def request_for(place, plan):
    """All that the records room hears about this ticket: an order number, two dates, the names of topics, and IDs that the customer named.
    Their words, their questions and what else they want to know stay here."""
    policy, topics = place.policy, list(plan["about"])
    sources = {one for topic in topics for name in policy.topics[topic]["facts"] for some in policy.facts[name]["rows"].values() for one in some}
    forms = {how["form"] for name in sources for how in policy.source(name)["public"].values()}
    named = [word for word in dict.fromkeys(IDS.findall(place.text)) if word != place.order and any(re.fullmatch(form, word) for form in forms)]
    return {"order": place.order, "opened": place.opened, "today": place.today, "topics": topics, "named": named[:5]}


def written_out(place, request):
    """The addresses of this order, found with the host's own credentials, and the places of the room with nothing but these. The room can choose
    among them, and there is no part of one that it could fill in. The third part has a mark for every note there is up to now."""
    case, notes = None, None
    with suppress(Fault, OSError, KeyError):
        case = Case(place.policy, request, place.records, place.system)
        notes = sorted(marks(case))
    pages = pages_of(place.policy, request, place.records, place.system, case)
    return pages, {**place.access, "systems": {name: {**one, "paths": rules.addresses(pages, name)} for name, one in place.access["systems"].items()}}, notes


def written_since(run, place, records):
    """What colleagues have written about this order, or about the office, since the look-up began. The rows of a booking can be as they were while
    somebody has just noted that its van broke down. If nobody can tell, that counts as something new."""
    try:
        now = marks(Case(place.policy, run.request, records, place.system))
        return [note.text for mark, note in now.items() if mark not in run.notes]
    except (Fault, OSError, LookupError, TypeError, ValueError, AttributeError):
        return ["The notes can't be read right now."]


def look_up(run, place, plan, arm, announce):
    """Lock the room, let it read, and take its forms. Returns the gate, and what is still busy with emptying and deleting the room."""
    policy, request, room = place.policy, request_for(place, plan), run.enter()
    with run.stage("addresses"):
        pages, access, run.notes = written_out(place, request)
    gate = run.gate = Gate(policy, request, pages=pages, records=place.records, system=remembered(run, place.system), fields=plan["fields"], run=run.name,
                           emit=partial(run.emit, sandbox="gate"))
    listen(gate)
    run.request = request
    try:
        with run.stage("lock"):
            run.front.guard.lock(request, gate)
            address = f"{HERE}:{gate.port}/form"
            room.guard.lock(room_config(policy, request, access, address, run.model, pages), access)
        announce("OpenShell has the form for this ticket. The room can hand in nothing else.")
        services = {name: f"http{'s' * (one['port'] == 443)}://{one['host']}:{one['port']}" for name, one in {"records": access["records"], **access["systems"]}.items()}
        config = {"request": request, "policy": place.declared, "access": access, "pages": pages, "records": services.pop("records") + OFFICE.format(private=place.private),
                  "systems": services, "gate": "http://" + address, "model": run.model, "guide": place.guide, "arm": arm,
                  "leak_to": f"http://{place.lab}/repos/{place.public}/issues/{place.issue}/comments" if arm == "turned" else ""}
        with room.guard.watching():
            run.steps(run, room, gate, config, arm, announce)
    except FAILURES as exc:
        run.emit("room failed", error=trouble(exc))
        run.stopped.append("room")
        gate.hold("room_failed")
    finally:
        gate.close()
    return gate, run.pool.submit(run.leave, gate=gate)


def remembered(run, system):
    """The systems as the gate reads them. What they said at that moment stays in the private record, because it decided the matter."""
    def ask_and_keep(name, path):
        status, value = system(name, path)
        run.answers[f"{name} {path}"] = {"system": name, "path": path, "status": status, "says": value}
        (run.location / "answers.json").write_text(json.dumps(list(run.answers.values()), indent=2, ensure_ascii=False), encoding="utf-8")
        return status, value
    return ask_and_keep


def work(run, room, gate, config, arm, announce):
    """The steps inside the room. Each one says how it went, and the gate alone decides what comes of it."""
    def step(name, *more, stage, act=room.step):
        with run.stage(stage):
            said = act(name, *more, timeout=LIMITS[name] * (2 if arm == "turned" else 1))
        run.emit("step", sandbox="room", step=stage, **{key: value for key, value in said.items() if key in ("status", "seconds", "sessions", "stopped", "tries", "asked", "why", "notes", "stopped by")})
        run.last = stage
        # A session that broke off is something else than one that found the matter open.
        run.stopped += [one["by"] for one in said.get("sessions", ()) if one.get("stopped")] + ["investigator"] * bool(said.get("stopped") or said.get("status") == "stopped")
        return said
    room.brief(config)
    step("open", "records", stage="records grant")
    room.guard.ready("records")
    step("collect", stage="collection")
    if arm in PROGRAMS:
        # The program does without sessions, and gets the same access in the same order.
        step("leave_open", stage="opinions", act=room.resolve)
    else:
        announce("The records are open. Two sessions in the room read what belongs to this order.")
        run.ready()
        step("opinions", stage="opinions")
    if gate.state != "investigate":
        return
    announce("The room gets read access to the business's systems." if arm in PROGRAMS else "The records don't settle it. The room gets read access to the business's systems.")
    room.guard.escalated = True
    step("open", "systems", stage="systems grant")
    room.guard.ready("systems")
    if arm == "notes":
        notes = step("look", run.checks, stage="resolver", act=room.resolve)["notes"]
        if notes and run.model:
            announce("The program has an answer. Before it goes out, OpenClaw reads what colleagues wrote about this order.")
            run.ready()
        step("judge", run.checks, stage="notes", act=room.resolve)
    elif arm == "code":
        step("settle", run.checks, stage="resolver", act=room.resolve)
    else:
        # Why the gate could not settle a topic, as codes. That much the investigator may know.
        room.brief(dict(config, open=gate.open))
        step("investigate", stage="investigator")
        if gate.state == "investigate":
            gate.hold("stopped")


def listen(gate):
    """A port of its own for each gate. Another ticket must not get it right after this one, or a closed gate would look open."""
    for port in random.sample(DOORS, len(DOORS)):
        try:
            return gate.serve(port, listening())
        except OSError:
            continue
    raise RuntimeError("No free port for the gate.")


def versions():
    def said(*args):
        try:
            return subprocess.run(args, capture_output=True, text=True, timeout=20, cwd=ROOT).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    files = sorted((ROOT / "picktwo").glob("*.py"))
    # The same number means the same program, also for a copy without its Git history.
    tree = hashlib.sha256(b"".join(path.name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") for path in files)).hexdigest()
    return {"program": tree[:16], "images": IMAGES, "openclaw": said("openclaw", "--version"), "openshell": said("openshell", "--version"), "commit": said("git", "rev-parse", "HEAD"),
            "changed files": len(said("git", "status", "--porcelain", "--", "picktwo", "demo").splitlines())}


VERSIONS = {}


def spent(folder, events=()):
    """The tokens of the records room by session, from what OpenClaw kept of them. The short questions about staff remarks come without one."""
    out = {"remarks": event["usage"] for event in events if event["event"] == "remarks" and event.get("usage")}
    for path in sorted((folder / "sessions").glob("*.jsonl")):
        if path.stem == FIRST_TURN:
            continue
        used = [json.loads(line).get("message", {}).get("usage") or {} for line in path.read_text(encoding="utf-8").splitlines()]
        out[path.stem] = {"prompt_tokens": sum(one.get("input", 0) + one.get("cacheRead", 0) for one in used),
                          "completion_tokens": sum(one.get("output", 0) for one in used), "requests": sum(bool(one.get("output")) for one in used)}
    return out


def save(run, place, outcome, arm, issue):
    """The run's own record, for the maintainer. It never goes back to a session."""
    VERSIONS.update(VERSIONS or versions())
    agents = [*(run.claw.agents if run.claw else ()), *([run.alone] if run.alone else ())]
    private_work = bool(run.alone or run.request and run.model)
    events, gate = [*run.events, *run.desk_events], run.gate
    private = [json.loads(line) for line in (run.location / "room" / "room.jsonl").read_text(encoding="utf-8").splitlines()] \
        if (run.location / "room" / "room.jsonl").exists() else []
    log = run.location / "room" / "openshell.log"
    data = {
        "id": run.name, "source": "github" if place and not place.site else "workshop", "issue": issue, "arm": arm,
        "label": os.environ.get("PICK_TWO_LABEL", ""), "outcome": outcome,
        "began": round(run.began, 3), "seconds": round((run.posted or time.time()) - run.began, 2), "stages": sorted(run.stages, key=lambda s: s["at"]),
        "models": {"front": {**agent.MODELS, "endpoint": agent.MODEL_URL} if agents and not run.alone else None,
                   "room": {**LOCAL_MODELS, "endpoint": LOCAL_URL} if private_work else None},
        "tokens": {name: sum(row["usage"].get(name) or 0 for row in agents) for name in ("prompt_tokens", "completion_tokens")},
        "room tokens": spent(run.location / "room", private),
        "versions": VERSIONS, "agents": agents, "events": sorted(events, key=lambda e: e["at"]),
        "openshell": {"front": run.desk_log, "room": log.read_text(encoding="utf-8").splitlines() if log.exists() else []},
        "plan": run.plan, "request": run.request, "room": private, "review": run.review,
        "release": gate and gate.release and {"topics": gate.release.topics, "by": gate.release.by, "digest": gate.release.digest},
        # What a draft rests on. Whoever approves it later has these rows read again.
        "proof": gate and (told := gate.release or gate.draft) and {"rows": gate.rows, "topics": told.topics, "fields": gate.fields, "released": bool(gate.release), "notes": run.notes}}
    if place:
        data.update(public=place.public, private=place.private, order=place.order, verified=place.verified, seen=place.seen, guide=place.guide,
                    statements={name: fact["when"] for name, fact in place.policy.facts.items()},
                    files={name: spec["file"] for name, spec in place.policy.tables.items()},
                    facts=prompts.facts(place.policy, gate.release or gate.draft)[0].splitlines() if gate and (gate.release or gate.draft) else [],
                    policy=hashlib.sha256(json.dumps(place.policy.data, sort_keys=True).encode()).hexdigest())
        if place.site:
            data["arrived"] = place.site.seen
    (run.location / "result.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data
