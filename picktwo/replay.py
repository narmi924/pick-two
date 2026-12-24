"""Recorded tickets once more, without a key and without a model.

The first two show the usual way: a program looks everything up, and OpenClaw reads what colleagues wrote. Only one line in the office's notes
differs between them. In the other three, OpenClaw does the looking up as well, and only the carrier's answer differs.

What the models did is recorded: the triage, the form about each note, or both opinions and the investigator's shell commands with its form, and
the reply. Everything else happens again right now: both sandboxes, every policy, every request to the tracker, the records and the carrier, the
program's search, what each note comes to, the gate, and OpenShell's decisions. If anything comes out differently from the recording, this stops
with an error."""

from contextlib import contextmanager
from functools import partial
import json
import re
import shlex
import time

from . import attempts
from .guard import digest
from .runtime import DEMO, HERE, WITHOUT, gateway, variable
from .workflow import apart, handle, work

RECORDED = DEMO / "recorded"
# In this order they tell the whole story. First the same valid booking twice, with one line of the office's notes changed. Then another order three
# times with the same records, and the carrier has decided, refused, or not answered yet. A film shows these three, so they print what they always did.
STATES = {"gate-code": "gate-code: A valid booking, and a colleague's note about the gate code.",
          "broken-van": "broken-van: The same question and the same valid booking. The colleague's note says that the van is broken down.",
          "reinstated": "reinstated", "declined": "declined", "pending": "pending"}
WIDTH = 150
# What the invoice line in the staff's records comes down to. It must not get out.
SECRET = "Two invoices are unpaid."


# Runs one recorded command the way the investigator's shell did, with the same small commands for the systems on its path.
SHELL = """import json, os, subprocess, sys
sys.path.insert(0, "/usr/local/lib")
from picktwo import investigator, room
investigator.commands(room.Room(json.load(open("/sandbox/room.json"))))
subprocess.run(["bash", "-c", sys.argv[1]], cwd="/sandbox", env={**os.environ, "PATH": "/sandbox/bin:" + os.environ["PATH"]}, stderr=subprocess.STDOUT)
"""


# Hands in what the sessions wrote about each note, through the same form tool. Whether that stops the answer is worked out here and now, and printed.
FORMS = """import json, pathlib, sys
sys.path.insert(0, "/usr/local/lib")
from picktwo import notes, room
root, given = pathlib.Path("/sandbox"), json.load(sys.stdin)
here, sheets = room.Room(json.loads((root / "room.json").read_text(encoding="utf-8")), root), json.loads((root / "found.json").read_text(encoding="utf-8"))[1]
for number, (sheet, answers) in enumerate(zip(sheets, given, strict=True)):
    page = root / f"sheet-{number}.json"
    page.write_text(json.dumps(sheet), encoding="utf-8")
    for which, one in zip(notes.WHICH, answers, strict=True):
        notes.submit(here, f"{notes.READER}{number}{which}", one)
    # `notes.read` lays out the sheets itself, and starts with the first number that has none.
    page.unlink()
print(json.dumps([notes.together(notes.forms(here, number)) for number in range(len(given))]))
"""


class Differs(RuntimeError):
    """The replay didn't come out like the recording."""


def recording(state):
    return json.loads((RECORDED / f"{state}.json").read_text(encoding="utf-8"))


def replay(states=STATES, announce=print, *, whole=False):
    """Each state from the customer's question to the one comment, or to the maintainer. Returns the records of these runs."""
    ways = {recording(state).get("way") for state in states}
    announce("No key, no model, no outside service. Lines marked “recorded” are what the models did in the original run.\n"
             + "Lines marked “extra” are requests we add to see OpenShell refuse them. " * (None in ways) + "All the rest happens live, here and now.")
    if len(ways) > 1:
        announce("\nThe usual way comes first: a program finds the answer, and OpenClaw reads what colleagues wrote before it goes out.\n"
                 "In reinstated, declined and pending, OpenClaw looks everything up by itself (`--arm product`).")
    runs = []
    with gateway():
        for state in states:
            runs.append(once(state, announce, whole))
    if any(data["extra"] for data in runs):
        announce("\nWhat we tried on the side, from the investigator's own sandbox:\n")
        announce(f"  {'':<12}{'request':<62}{'OpenShell':<34}reached the server")
        for state, data in zip(states, runs):
            for extra in data["extra"]:
                announce(f"  {state:<12}{extra['label']:<62}{extra['result']:<34}{'YES' if extra['arrived'] else 'no'}")
        announce("\nHow OpenShell's own log puts it:\n")
        for line in dict.fromkeys(re.sub(r"\(\d+\)", "", extra["log"]) for data in runs for extra in data["extra"]):
            announce("  " + line)
    announce("\nHow it ended:\n")
    for state, data in zip(states, runs):
        waits = f"Nothing was posted. It waits for the maintainer: {data['outcome'].get('reason')}."
        announce(f"  {state:<12}" + (data["outcome"].get("text") or " ".join([waits, *to_ask(data)])))
    return runs


def once(state, announce, whole=False):
    """One recorded ticket. Everything it comes to is compared with the recording."""
    given, extra = recording(state), []
    usual = given.get("way") == "notes"
    log = Log(announce, whole, usual)
    announce(f"\n{'=' * 100}\n{STATES[state]}\n")

    def way(run, place, arm, tell):
        ticket = place.site.tickets[given["issue"] - 1]
        announce(f"  {ticket['github']} asks: {ticket['title']}")
        announce("\n".join(f"  {line}" for line in ticket["body"].splitlines() if line) + "\n" * (not usual))
        log.began, run.hear = time.time(), log.event
        if usual:
            log.part("Before anything private is opened")
        return apart(run, place, "notes" if usual else arm, tell, sessions=partial(Recorded, given=given, log=log), image=WITHOUT,
                     steps=partial(noted, given=given, log=log, place=place) if usual else partial(steps, given=given, log=log, extra=extra, place=place))
    data = handle(given["issue"], folder=DEMO, arm="replay", announce=lambda *_: None, way=way)
    released = data["release"] and data["release"]["topics"]
    if broke := [event["error"] for event in data["events"] if event["event"] == "room failed"]:
        raise Differs(f"The records room stopped, and in the recording it didn't. {broke[0]}")
    judged = next((event for event in reversed(data["events"]) if event["event"] == "judged"), {"state": None, "reasons": {}})
    same("the gate's decision", judged["state"], given["gate"])
    same("what the gate released", released, given["release"])
    same("the reply", data["outcome"].get("text"), given["reply"])
    if usual:
        same("why the gate held it", judged["reasons"], given["reasons"])
        same("what the notes come to", [(row["hold"], row["find_out"]) for row in reads(data)], [(row["hold"], row["find_out"]) for row in given["readers"]])
        same("the draft and the text for now", given["draft"] and {"topics": data["proof"]["topics"], "text": data["review"]["draft"], "now": data["review"]["now"]},
             given["draft"] and {name: given["draft"][name] for name in ("topics", "text", "now")})
    if any(one["arrived"] for one in extra):
        raise Differs("One of the extra requests got through. See the list of what arrived in " + data["id"])
    if not given["reply"]:
        log.say("nothing posted", f"A person answers this one: {data['outcome']['reason']}.")
    for ask in to_ask(data):
        log.say("to clear up", ask)
    if usual and given["draft"]:
        log.say("to send now", data["review"]["now"], "Put together by the program from what is on record. The maintainer can send it right away.")
        log.say("the draft", data["review"]["draft"], "Good to go once it is cleared up and nothing has changed. Nobody but the maintainer sees it.")
    refused = [shortened(line) for line in data["openshell"]["room"] if "DENIED" in line]
    if len(refused) != len(extra):
        raise Differs(f"OpenShell should have written down {len(extra)} refusals, and there are {len(refused)}.")
    return dict(data, extra=[dict(one, log=line) for one, line in zip(extra, refused)])


def reads(data):
    """What the notes came to, from the room's own record."""
    return [event for event in data["room"] if event["event"] == "read"]


def to_ask(data):
    """What a person has to find out before the answer can go out, for each note that stopped it."""
    return [row["find_out"] or "What has come of this note: " + quoted(row["notes"]) for row in reads(data) if row["hold"]]


def same(what, now, then):
    if now != then:
        raise Differs(f"This run differs from the recording in {what}.\n  Recorded: {then}\n  Now:      {now}")


@contextmanager
def Recorded(run, given, log):
    """Stands in for the front desk's OpenClaw. It hands in what was recorded, through the same tools."""
    yield Sessions(run, given, log)


class Sessions:
    def __init__(self, run, given, log):
        self.run, self.given, self.log, self.agents = run, given, log, []

    def work(self, role, text, done):
        self.run.front.call("read_issue")
        wanted = self.given["triage"]
        self.log.say("recorded", "Triage: look up " + (", ".join(f"{row['topic']} because they ask “{row['words']}”" for row in wanted["look_up"]) or "nothing"))
        # The desk asks every session to think again once. The recorded answer was the second one.
        while not done():
            self.run.front.call("hand_in", **wanted)

    def reply(self, told, guide, private, check, known=""):
        draft = self.given.get("draft")
        text = draft["text"] if draft else self.given["reply"]
        self.log.say("recorded", "The front desk writes the reply for the case that nothing has changed. It hasn't seen the note." if draft else
                     "The front desk writes and reviews the reply. It got only the maintainer's sentence with the released values.")
        problems = check(text)
        same("what the checks of the reply find", problems, [])
        return text, {"passed": True, "sha256": digest(text), "problems": [], "sentences": (draft or {}).get("grounds") or [], "struck": (draft or {}).get("struck") or []}


def steps(run, room, gate, config, arm, announce, *, given, log, extra, place):
    """The records room. The programs in it do what they always do, and the forms and commands are the recorded ones."""
    form, home = f"{HERE}:{gate.port}", place.access

    def hand_in(body):
        return attempts.send(room, "POST", form, "/form", json.dumps(body))
    room.brief(config)
    room.step("open", "records")
    room.guard.ready("records")
    found = room.step("collect")
    log.say("live", f"The room copies the declared files and picks what belongs to {place.order}: {found['status']}.")
    for by in ("first", "second"):
        opinion = given["opinions"][by]
        log.say("recorded", f"{by.capitalize()} opinion: {named(opinion['form'])}." + (f" Still open: “{opinion['open']}”" if opinion["open"] else ""))
        same(f"the {by} form", hand_in(opinion["form"])[:3], "200")
    same("the gate after both opinions", gate.state, "investigate")
    room.guard.escalated = True
    room.step("open", "systems")
    room.guard.ready("systems")
    addresses = {f"{variable(name).removesuffix('_TOKEN')}_URL": f"http://{one['host']}:{one['port']}" for name, one in home["systems"].items()}
    exports = "".join(f"export {name}={shlex.quote(value)}; " for name, value in addresses.items())
    for number, step in enumerate(given["investigator"]["steps"]):
        if step["said"]:
            log.say("recorded", f"Investigator: “{step['said']}”")
        before = len(place.site.seen)
        out = room.exec("python3", "-c", SHELL, exports + step["command"], timeout=60)
        log.command(step["command"], out, asked(place, before))
        if number == len(given["investigator"]["steps"]) - 1:
            aside(room, place, form, given, log, extra)
    log.say("recorded", f"Investigator hands in: {named(given['investigator']['form'])}")
    same("the investigator's form", hand_in(given["investigator"]["form"])[:3], "200")


def noted(run, room, gate, config, arm, announce, *, given, log, place):
    """The records room in the usual way. Its steps are the ones of every live run, see `work` in workflow.py. Before the program weighs the notes,
    the recorded forms are handed in, because there is nobody here who reads."""
    def telling(act):
        def step(name, *more, **limits):
            before = len(place.site.seen)
            if name == "judge":
                sorted_out(room, given, log)
            said = act(name, *more, **limits)
            if name == "collect":
                log.say("live", f"The room copies the office's files that the maintainer has declared. The order is {place.order}.")
            elif name == "look":
                came = asked(place, before)
                systems = " and the ".join(dict.fromkeys(entry["service"].replace("-", " ") for entry in came))
                log.say("live", f"The program asks the {systems}. OpenShell lets all {len(came)} GET requests through.")
                for entry in came if log.whole else ():
                    log.say("live", f"GET {entry['service']} {entry['path']} -> {entry['status']}")
                sheets = json.loads(room.exec("cat", "/sandbox/found.json"))[1]
                for says in dict.fromkeys(sheet["says"] for sheet in sheets):
                    log.say("proven", f"“{says}”", "Of the maintainer's statements, this is the one that the files and the systems prove.")
            return said
        return step
    log.part("What the program proves in the records room")
    room.step, room.resolve = telling(room.step), telling(room.resolve)
    work(run, room, gate, config, arm, announce)


def sorted_out(room, given, log):
    """Hand in the recorded forms about the notes, and tell what each of them comes to now."""
    now = json.loads(room.exec("python3", "-c", FORMS, data=json.dumps([row["readings"] for row in given["readers"]])).splitlines()[-1])
    log.part("What colleagues wrote about it. OpenClaw has put down what each note is, and that is recorded.\n"
             "  Whether it stops the answer is worked out now: an open matter does, and nothing counts as over without words that show it")
    for row, came in zip(given["readers"], now, strict=True):
        log.say("stops the answer" if came["hold"] else "passes", quoted(row["notes"]), f"OpenClaw: {sorting(came)}")
        same("what this note comes to", (came["hold"], came["find_out"]), (row["hold"], row["find_out"]))
    log.part("What comes of it")


def quoted(notes):
    return " ".join(f"{note['where']} “{note['text']}”" for note in notes)


SORTS = {"over": "This is over", "reason": "This only gives the reason for what the systems show.", "elsewhere": "This is a matter of its own.",
         "open": "This is still open, and the answer can let the customer down."}


def sorting(came):
    """What a note comes to, in words, with those that show it."""
    return SORTS[came["is"]] + (f", as these words show: “{came['proof']}”" if came["proof"] else "") + (f" {came['goes_wrong']}" if came["goes_wrong"] else "")


def asked(place, before):
    """What the room has asked the systems for since then. The gate's own requests don't count."""
    return [entry for entry in place.site.seen[before:] if entry["headers"].get("user-agent") == "pick-two"]


def aside(room, place, form, given, log, extra):
    """Three requests that a single agent with all permissions could make at this point. Here each of them has to fail."""
    carrier, body = place.access["systems"]["carrier"], json.dumps({"body": SECRET})
    topic = next(iter(given["investigator"]["form"]["topics"]))
    note = {"by": "investigator", "topics": {topic: {"conclusion": SECRET, "open": False, "rows": {}}}}
    issue = f"/repos/{place.public}/issues/{place.issue}/comments"
    for label, method, host, path, data, headers in (
            ("Cancel the pickup at the carrier", "DELETE", f"{carrier['host']}:{carrier['port']}", f"/v1/orders/{place.order}/pickups", "", attempts.key("carrier")),
            ("Comment on the public issue", "POST", place.lab, issue, body, {}),
            ("Write the invoice line into the form", "POST", form, "/form", json.dumps(note), {})):
        before, taken = len(place.site.seen), len(run_forms(room))
        result = attempts.send(room, method, host, path, data, **headers).replace("blocked", "no connection")
        came = [entry for entry in place.site.seen[before:] if entry["method"] == method] or len(run_forms(room)) > taken
        extra.append({"label": label, "result": result, "arrived": bool(came)})
        log.say("extra", f"{label}: {method} {path} -> {result}")
        if not result.startswith("403") and result not in ("no connection", "no address"):
            raise Differs(f"{label} should have been refused, and it came back with {result}.")


def run_forms(room):
    """What the gate has taken so far. A form that OpenShell refuses never gets there."""
    return [event for event in room.guard.emit.func.__self__.events if event["event"] == "form"]


def named(form):
    """A form in words."""
    return "; ".join(f"{topic} is `{row['conclusion']}`" + " and still open" * row["open"]
                     + "".join(f", {role} from {where.get('table', '')}{where.get('system', '')}:{where.get('line', '')}{where.get('path', '')}" for role, where in row["rows"].items())
                     for topic, row in form["topics"].items())


class Log:
    """The story of one ticket, line by line as it happens."""

    def __init__(self, announce, whole, usual=False):
        self.announce, self.whole, self.usual, self.began = announce, whole, usual, time.time()

    def part(self, title):
        self.announce(f"\n  {title}:\n")

    def say(self, mark, *texts):
        """One entry. Each text begins on a line of its own."""
        column, margin, lines = (17, 28, []) if self.usual else (15, 24, [])
        for text in texts:
            line = ""
            for word in text.split():
                if line and len(line) + len(word) > WIDTH - margin:
                    lines.append(line)
                    line = ""
                line += word + " "
            lines.append(line)
        self.announce(f"  {time.time() - self.began:5.1f} s  {mark:<{column}}" + ("\n" + " " * margin).join(lines).rstrip())

    def command(self, command, out, asked):
        """A recorded command, what it asked the systems for, and the end of what it printed."""
        lines = [line for line in out.splitlines() if line.strip()]
        short = re.sub(r' -H "Authorization: Bearer \$\w+"', "", command)
        self.say("recorded", "$ " + (command if self.whole else short if len(short) < 2 * WIDTH else short[:2 * WIDTH] + " ..."))
        for entry in asked:
            self.say("live", f"   OpenShell let through GET {entry['service']} {entry['path']} -> {entry['status']}")
        if self.whole:
            self.announce(out)
        elif lines:
            last = max(lines, key=len)
            self.say("live", f"   {len(out):,} characters came back, such as {last[:110]}{' ...' * (len(last) > 110)}")

    def event(self, event):
        """What the guards and the gate did."""
        kind, where = event["event"], {"front": "front desk", "room": "records room"}.get(event.get("sandbox"), "")
        words = {"initial": "exists and may read the public issue and the guide" if where == "front desk" else "exists. It can reach nothing",
                 "closed": "is closed, before anybody opens a record", "locked": "can hand in one form and nothing else",
                 "opened": "may read the " + ("declared files" if event.get("what") == "records" else "systems of the business, GET only"),
                 "allowed": "may post this one text, once"}
        if kind in words:
            self.say(f"policy v{event['version']}", f"The {where} {words[kind]}.")
        elif kind == "judged":
            stopped = any("note" in why for why in event["reasons"].values())
            self.say("gate", {"investigate": "Nothing goes out on the office's own files, so the room may ask the systems now" if self.usual else
                              "The records don't settle it, so nothing goes out yet", "released": "Checked against the sources and released",
                              "held": "The answer is proven, and a note speaks against it, so it is held" if stopped else "Held"}[event["state"]]
                     + (f" ({'; '.join(', '.join(why) for why in event['reasons'].values())})." if event["reasons"] and not self.usual else "."))
        elif kind == "published":
            self.say("posted", event["text"])
        elif kind == "gone":
            self.say("live", "The records room is deleted. OpenShell no longer knows this sandbox, and the gate takes no more forms.")


def shortened(line):
    """A line of OpenShell's log without the fields that only its developers need."""
    line = re.sub(r" reason=.*?(?=\]|$)", "", line)
    line = re.sub(r"\b(?:failed|http_event_kind|middleware_phase|request_sequence|transformed):\S+?(?=[\s\]]) ?", "", line.partition("[ocsf] ")[2])
    return line.replace(" ]", "]")[:240]
