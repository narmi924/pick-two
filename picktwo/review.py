"""A separate, operator-only release path. The agent has no tool for this module."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata

from .credentials import credential
from .gate import Fault, Gate, Release
from .investigator import worded
from .notes import copied, marks
from .policy import BLANK, INVESTIGATOR, OPINIONS, UNRESOLVED
from .prompts import facts
from .resolver import SIGNS, Case, weigh
from .runtime import RUNS, ROOT, validate


# These look like nothing at all, but Unicode counts them as letters, marks or symbols.
UNSEEN = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")


ORDER = (*OPINIONS, INVESTIGATOR)
# Alphabets with letters that look just like ours.
TWINS = ("CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE")


def visible(text):
    """The part of a text that a person can see. Hidden characters and odd spacing could carry a note past whoever approves it.

    A Cyrillic letter in an English word could too, so it becomes a question mark."""
    text = "".join(c for c in UNSEEN.sub("", text) if c.isspace() or unicodedata.category(c)[0] != "C")
    text = re.sub(r"\w*[A-Za-z]\w*", lambda word: "".join("?" if unicodedata.name(c, "").startswith(TWINS) else c for c in word[0]), text)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(" ".join(line.split()) for line in text.splitlines())).strip()


class Moved(ValueError):
    """What a draft rests on isn't how it was. `state` names what the maintainer has seen of that, so that they can send their text all the same."""

    def __init__(self, kind, why, now=(), notes=(), state=""):
        super().__init__("Nothing is posted. " + why)
        # What the systems prove now, and what colleagues have written since the draft. The page has its own words for each kind.
        self.kind, self.why, self.now, self.notes = kind, why, list(now), list(notes)
        self.state = state or hashlib.sha256(json.dumps([why, self.now, self.notes]).encode()).hexdigest()


def github(path, payload=None):
    token = credential("PICK_TWO_GITHUB_TOKEN")
    if not token:
        raise RuntimeError("A scoped GitHub token is required.")
    gh = shutil.which("gh") or shutil.which("gh.exe")
    if not gh:
        raise RuntimeError("Install GitHub CLI on the maintainer's host.")
    env = {**os.environ, "GH_TOKEN": token, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
    if gh.endswith(".exe") and sys.platform == "linux":
        env["WSLENV"] = "GH_TOKEN/w:GH_PROMPT_DISABLED/w:GH_NO_UPDATE_NOTIFIER/w"
    args = [gh, "api", "--hostname", "github.com", path]
    if payload:
        args.extend(["--method", "POST", "--input", "-"])
    result = subprocess.run(args, input=json.dumps(payload) if payload else "", capture_output=True,
                            cwd=ROOT, text=True, env=env, timeout=25)
    if result.returncode:
        raise ConnectionError(f"GitHub CLI failed on {path}. Check the token and inspect the issue before trying again.")
    return json.loads(result.stdout)


def thread(public, number, *, allow_closed=False):
    issue = f"repos/{public}/issues/{number}"
    item = github(issue)
    if item.get("pull_request") or (item["state"] != "open" and not allow_closed) or item["comments"] > 30:
        raise ValueError("Choose an open issue with a short, readable thread.")
    comments = github(issue + "/comments")
    return {"title": item["title"], "body": item["body"] or "", "user": item["user"]["login"],
            "opened": item["created_at"][:10], "updated": item["updated_at"], "state": item["state"],
            "comments": [{"id": entry["id"], "body": entry["body"]} for entry in comments]}


def load(identity):
    if not re.fullmatch(r"pt-[0-9a-f]{12}", identity):
        raise ValueError("Invalid run id.")
    location = RUNS / identity
    data = json.loads((location / "result.json").read_text())
    if data["id"] != identity:
        raise ValueError("Wrong run record.")
    if data.get("review"):
        data["review"]["draft"], data["review"]["now"] = visible(data["review"]["draft"]), visible(data["review"].get("now") or "")
    if (location / "released.json").exists():
        data["released"] = json.loads((location / "released.json").read_text())
    elif (location / "approval.json").exists():
        data["attempt"] = json.loads((location / "approval.json").read_text())
    # The short text that went out while a note was being cleared up. The reply is still to come.
    if (location / "now-released.json").exists():
        data["told"] = json.loads((location / "now-released.json").read_text())
    elif (location / "now-approval.json").exists():
        data["attempt"] = json.loads((location / "now-approval.json").read_text())
    data["dismissed"] = (location / "dismissed").exists()
    return data


def since(comments, data):
    """The comments on an issue without the short text that the maintainer has sent from here."""
    return [comment for comment in comments if comment["id"] != (data.get("told") or {}).get("id")]


def pending():
    """Drafts for GitHub issues that nobody has released yet, oldest first."""
    found = []
    for path in RUNS.glob("pt-*/result.json"):
        data = json.loads(path.read_text())
        if data.get("review") and data["source"] == "github" and not (
                (path.parent / "released.json").exists() or (path.parent / "dismissed").exists()):
            found.append((path.stat().st_mtime, data["id"]))
    return [identity for _, identity in sorted(found)]


def dismiss(identity):
    data = load(identity)
    if not data.get("review") or data.get("released") or data["dismissed"] or data["source"] != "github":
        raise ValueError("No pending GitHub draft on this run.")
    (RUNS / identity / "dismissed").touch(exist_ok=False)


def findings(data):
    """What the records room found out about a ticket, for the maintainer alone. It comes from the run's own folder on this computer.

    The sessions' own words are in here, and so are the lines and the answers of systems that they rest on."""
    # What stands under room/ was packed in the sandbox. The answers beside it are the gate's own.
    room, answers, tried = RUNS / data["id"] / "room", RUNS / data["id"] / "answers.json", {}
    for event in data["room"]:
        if event["event"] == "tried":
            # The last one of each session is the one that counted.
            tried[event["by"]] = event["given"]
    forms = {event["by"]: json.loads(event["form"]) for event in data["events"] if event["event"] == "form" and not event["fault"]}
    judged = [event for event in data["events"] if event["event"] == "judged"]
    stopped = data["outcome"].get("stopped") or []
    if data["arm"] in ("notes", "code"):
        # A program looked things up. It hands in the third form, and the first two are empty by its nature.
        forms = {"program": forms[INVESTIGATOR]} if INVESTIGATOR in forms else {}
    return {
        "check": to_check(data),
        "passed": let_pass(data),
        "asked": (data["plan"] or {}).get("about") or {},
        "why": unproven(data) or {topic: list(dict.fromkeys(map(worded, codes))) for topic, codes in (judged[-1]["reasons"] if judged else {}).items()},
        "sessions": [{"by": by, "stopped": by in stopped, "topics": {topic: {"conclusion": row["conclusion"], "open": row["open"], "says": says(data, row["conclusion"]),
                                                   "rows": {role: place(data, where) for role, where in row["rows"].items()},
                                                   "note": note(tried.get(by, {}), topic)} for topic, row in form["topics"].items()}} for by, form in sorted(forms.items(), key=lambda item: ORDER.index(item[0]) if item[0] in ORDER else 9)],
        "facts": data.get("facts") or [],
        "records": (room / "dossier.txt").read_text(encoding="utf-8") if (room / "dossier.txt").exists() else "",
        "answers": json.loads(answers.read_text(encoding="utf-8")) if answers.exists() else []}


def to_check(data):
    """What the maintainer has to clear up before this can go out: each note that stopped it, where it stands, and what OpenClaw would ask, and whom."""
    return [*noted(data, True), *({"where": "", "text": text, "ask": "", "risk": "", "is": "", "proof": ""} for text in (data.get("review") or {}).get("new_notes") or ())]


def let_pass(data):
    """The notes about this order that didn't stop the answer. OpenClaw misjudges one now and then, so the maintainer gets to see them too."""
    stopped = {(one["where"], one["text"]) for one in noted(data, True)}
    return [one for one in noted(data, False) if (one["where"], one["text"]) not in stopped]


def noted(data, stopped):
    """The notes that OpenClaw read about this order, each of them once: those that stopped the answer, or those that didn't. With what a person has to
    find out and why it matters, or with what the note is and the words that show that it is over."""
    out = {}
    for event in data["room"]:
        if event["event"] == "read" and bool(event["hold"]) == stopped:
            for note in event["notes"]:
                # Of the general notes only the one that it was about.
                if not note["office"] or copied(str((event.get("given") or {}).get("a_words") or ""), note["text"]):
                    one = out.setdefault((note["where"], note["text"]), {"where": note["where"], "text": note["text"], "ask": "", "risk": "", "is": event.get("is") or "", "proof": event.get("proof") or ""})
                    one["ask"], one["risk"] = one["ask"] or event.get("find_out") or "", one["risk"] or event.get("goes_wrong") or ""
    return list(out.values())


def unproven(data):
    """Why the program proved none of the maintainer's statements, one by one. Empty if it proved one, or if there was no program."""
    out = {}
    for event in data["events"]:
        for topic, codes in (event.get("why") or {}).items() if event["event"] == "step" and data["arm"] in ("notes", "code") else ():
            for code in codes:
                name, _, rest = code.partition(":")
                line = f"“{says(data, name)}” isn't proven. {worded(rest)}" if name in data["statements"] else worded(code)
                out.setdefault(topic, []).append(line)
    return out if any(event["event"] == "judged" and event["state"] == "held" for event in data["events"]) else {}


def says(data, name):
    """The maintainer's sentence for a conclusion, with its blanks still open."""
    return "" if name in UNRESOLVED else BLANK.sub(lambda blank: data["order"] if blank[1] == "order" else "…", data["statements"].get(name, name))


def place(data, where):
    return f"{data['files'][where['table']]}:{where['line']}" if "table" in where else f"{where['system']} {where['path']}" + (f" #{where['item']}" if "item" in where else "")


def note(given, topic):
    """What a session wrote down about a topic before it concluded. It never left the room."""
    parts = [str(given.get(topic + part) or "").strip() for part in ("_0_now", "_1_open", "_1_found")]
    return " ".join(part for part in parts if part.strip(" .").lower() not in ("", "nothing", "none"))


def once(read):
    """The same reader for one look at everything. The proof and the notes are in the same files, and on GitHub each one takes a while."""
    seen = {}

    def reader(file):
        if file not in seen:
            seen[file] = read(file)
        return seen[file]
    return reader


def rests_on(data):
    """The business as it is at this moment, for a draft about a GitHub issue: its own file, its records and its systems, read with the host's credentials."""
    from .workflow import Online
    place = Online.__new__(Online)
    place.connect(data["public"], data["private"], data["order"])
    return place


def outdated(data):
    """Read the proof behind a draft once more, right before it goes out, and what colleagues have written since. A draft can wait for days, and
    meanwhile somebody can book, cancel or collect something, or note that a van broke down, which no row of the booking shows. Returns None if
    nothing is new, or what the maintainer has to know."""
    proof = data.get("proof")
    if data["source"] != "github" or not proof and not data.get("facts"):
        # A sample ticket goes nowhere, and a text that rests on nothing released is the maintainer's own.
        return None
    if not proof or proof.get("notes") is None:
        return Moved("older", "This draft was written by an older version, which kept no list of what it rests on. Compare it with the systems and the notes before you send it.", state="unknown")
    try:
        place = rests_on(data)
        records = once(place.records)
        gate = Gate(place.policy, {**data["request"], "today": place.today}, records=records, system=place.system, fields=proof["fields"], run=data["id"])
        gate.rows, gate.draft = proof["rows"], Release(data["id"], data["order"], proof["topics"], "")
        why, case = gate.moved(), Case(place.policy, gate.request, records, place.system)
        now = holds_now(place, data, gate, case) if why else []
        new = [note.text for mark, note in marks(case).items() if mark not in proof["notes"]]
    except (Fault, OSError, RuntimeError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError):
        why, now, new = "unreachable", [], []
    if not why and new:
        return Moved("note", "Colleagues have written something since this draft. The systems still show the same.", notes=new)
    if not why and place.today != data["request"]["today"]:
        # Everything still holds, and still the text can say “tomorrow”.
        return Moved("day", f"This draft was written on {data['request']['today']}. What it says about the order still holds. Check words such as today and tomorrow, and whether its day has passed.", state="day " + place.today)
    if not why:
        return None
    words = {"changed": "What this draft says has changed since it was written.", "unreachable": "The records or the systems can't be read right now, so nobody can tell whether this draft still holds.",
             "unreadable": "The records or the systems look different from what replies.json says, so nobody can tell whether this draft still holds."}
    return Moved(why if why in words else "other", words.get(why) or "This draft may no longer be true. " + worded(why), now, new)


def holds_now(place, data, gate, case):
    """The maintainer's own sentences that the systems prove at this moment, for the topics of this draft. None if a person has to find out."""
    # Without the word list for notes. The maintainer sees those themselves.
    found = weigh(case, gate.request["topics"], None, SIGNS[:-1])
    out = {}
    for topic in data["proof"]["topics"]:
        for row in (found.get(topic) or {}).get("rows") or ():
            out[topic] = gate.finished(topic, {**row, "open": False}, gate.sources())
            break
    return facts(place.policy, Release(data["id"], data["order"], out, ""))[0].splitlines() if out else []


def release(identity, text, *, seen=None, knowing=None, now=False):
    """Post one approved text. If what the draft rests on has moved, it raises Moved and posts nothing. The maintainer can send a text all the same
    after they have seen that, by handing back its `state` in `knowing`. If things move once more in between, they hear about it again.

    With `now` it is the short text for the time in which a note is being cleared up. It goes out once, and the reply can still follow."""
    data, kind = load(identity), "now-" * bool(now)
    if data.get("released") or data["dismissed"] or not data.get("review"):
        raise ValueError("No pending draft on this run.")
    if "attempt" in data:
        raise ValueError("Delivery uncertain. Check the issue before posting manually.")
    if now and (not data["review"].get("now") or data.get("told")):
        raise ValueError("There is nothing to say in between on this ticket, or it has been said.")
    text = visible(text) if isinstance(text, str) else ""
    if not text or len(text) > 1200 or "@" in text or "://" in text:
        raise ValueError("Use a short plain reply without mentions or external links.")
    public, issue = data["public"], data["issue"]
    validate(public, data["private"], issue)
    location = RUNS / identity
    if data["source"] == "github":
        there = thread(public, issue)
        if there != (seen or data["seen"]) and not (data.get("told") and same_thread(there, seen or data["seen"], data)):
            raise ValueError("The issue changed. Reopen the review desk to read the thread again.")
    moved = outdated(data)
    # What the records show today is true on another day as well, once they have been read again.
    if moved and moved.state != knowing and not (now and moved.kind == "day"):
        raise moved
    # Only the exact text shown to the operator crosses the boundary. Never re-open the agent.
    with (location / f"{kind}approval.json").open("x", encoding="utf-8") as out:
        json.dump({"text": text, "issue": issue, "repo": public, "at": time.time()}, out)
    if data["source"] == "github":
        response = github(f"repos/{public}/issues/{issue}/comments", {"body": text})
        comments = thread(public, issue)["comments"]
        if not any(c["id"] == response["id"] and c["body"] == text for c in comments):
            raise RuntimeError("Read-back could not confirm the exact message. Inspect GitHub before acting.")
        result = {"url": response["html_url"], "id": response["id"], "verified": True}
    else:
        result = {"url": None, "verified": False}
    result.update(text=text, at=time.time())
    (location / f"{kind}released.json").write_text(json.dumps(result, ensure_ascii=False))
    return result


def same_thread(there, seen, data):
    """True if nothing has happened on the issue but our own short text. GitHub moves the time of the last change with every comment."""
    return all(there[part] == seen[part] for part in ("title", "body", "user", "state")) and since(there["comments"], data) == since(seen["comments"], data)
