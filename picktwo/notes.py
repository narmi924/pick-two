"""OpenClaw reads what colleagues wrote about an order, before an answer goes out. It runs inside the records room.

A program has found the statement that the tables and systems prove, see resolver.py. What they show is on record, and that stays true. Whether the
customer can rely on it is another matter: a line such as “the van for this one is broken down” is in no system. Two sessions read each such
note, each by itself, and say what it is. Over, only the reason for something, a matter of its own, or still open so that the answer could let the
customer down. They say so on a form, and `verdict` checks it: whatever is said to be over needs the words that show it. One of the two is enough to
stop the promise, and then a person hears what to find out. Nobody in here can change the statement, take another one, or hand anything to the gate."""

from contextlib import suppress
from datetime import date, timedelta
import hashlib
import json
import re
import time

from picktwo.gate import Fault, later

READER = "reader"
# These two explain the tables and the systems. They say nothing about an order.
ABOUT = {"SCHEMA.md", "SYSTEMS.md"}
# Columns in which people write whole sentences, and how many words make a sentence in any other column.
WRITTEN, PROSE = re.compile(r"note|remark|comment|reason|memo", re.I), 6
STAMP = re.compile(r"20\d\d-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d)?)?")
# An ID such as PU-615, pass_12 or B12. A date doesn't begin with a letter.
ID = re.compile(r"\b[A-Za-z]{1,10}[-_]\d[\w-]*|\b[A-Z]{1,4}\d{2,}\b")
# Columns with what a customer is called.
CALLED = re.compile(r"github|name|company|contact|customer$|client|member$", re.I)
# Notes about the office in general count for so many days. At most so many sheets are filled in for one ticket. With more, a person answers.
RECENT, MOST = 14, 8
# Each note has two readers of its own.
WHICH = ("a", "b")
READERS = tuple(f"{READER}{number}{which}" for number in range(MOST) for which in WHICH)
# How many of them at the same time.
SIDE_BY_SIDE = 8
# So many seconds for one note, and so many times its form may come back.
LONGEST, CORRECTIONS = 240, 4
# Nemotron thinks about a note before it fills in the form, but not for long.
THOUGHTS = {"chat_template_kwargs": {"enable_thinking": True}, "reasoning_budget": 700}

PAGE = """You work in the back office of a small business. A customer has asked about order {order}. The answer is ready. A colleague has left a note, and you find out whether the answer can go out now or whether somebody has to clear up something first.

The answer, as of today, {today}:
1. What the systems show: “{says}”
2. What comes next for the customer: “{next}”

The public rules of the business:
{guide}

Everything on record up to the note, oldest first:
{before}

{note}

{since}

Colleagues write down what the systems don't know: what they heard on the phone, saw at the counter, agreed on, or are waiting for. Nobody updates or deletes a note.
How to read them:
- Take a colleague's word. What they say was found, fixed, entered or agreed is so, and nobody has to check it again.
- The systems are right about what they show, up to this minute, so nobody has to ask again whether something was booked, bought, scanned or sent. An entry from after the note shows how it went on with the thing that it records. It can't show what nobody entered, such as what is inside a parcel, who somebody is or whether a thing is whole, and an entry that would look the same with the trouble still there shows nothing.
- What the customer has done, wants or knows themselves is no news to them. It is open only if the office or a partner still has to do or decide something about it that changes the answer.
- A question about an invoice, a receipt, a login or the like can stay open for weeks. It is a matter of its own.
Fill in the form with the tool `room__hand_in`, once, in its order. If it comes back, correct what it says and call it again. Then stop."""
# What a note can be. Only the last one stops an answer.
OVER, OPEN = "over", "open"
KINDS = {OVER: "something was wrong or open, and the note itself or an entry after it shows that it is over",
         "reason": "it only gives the reason for what the systems show",
         "elsewhere": "over or not, nothing that this customer is told above or does next depends on it",
         OPEN: "it is still open, or nobody can tell, and the answer would be wrong or would let this customer down if it ends badly"}


class Note:
    """One thing a colleague wrote: where it stands, when it was written, and its words. `office` is true if it names no order and no customer, and
    `on` has the row that it was written on."""

    def __init__(self, where, at, text, office=False, on=""):
        self.where, self.at, self.text, self.office, self.on = where, at, text, office, on


def moment(text):
    """A date with its time as YYYY-MM-DD HH:MM. Without a time it was the beginning of that day, so whatever happened later that day is newer."""
    return f"{text[:10]} {text[11:16] or '00:00'}" if text else ""


def newest(row, clock=None):
    """The last time of day on a row. A date alone is mostly one that is planned."""
    return max((moment(value) for name, value in row.items() if name != clock and isinstance(value, str) and len(value) > 10 and STAMP.fullmatch(value)), default="")


def entries(text):
    """The notes of a file one by one, each with its line. An entry can run over several lines."""
    out, before = [], ""
    for at, line in enumerate(text.splitlines(), 1):
        if line.strip() and before.strip() and out and not re.match(r"\s*(?:[-*#>|]|\d)", line):
            out[-1] = out[-1][0], out[-1][1] + " " + line.strip()
        elif line.strip() and not line.startswith("#"):
            out.append((at, line.strip().lstrip("-* ")))
        before = line
    return out


def own_rows(case):
    """Every row that belongs to this order, old ones as well, with its table and its line."""
    for table, spec in case.policy.tables.items():
        with suppress(Fault):
            for at, row in enumerate(case.sources.lines(table), 1):
                if row and not spec.get("shared") and case.sources.mine(table, row):
                    yield table, at, row


def ids(case):
    """The numbers of this order, of its things and of its customer, as the tables and the systems have them. People also write PK-482915 as 482915."""
    found = {case.order, *(one for _, _, row in own_rows(case) for value in row.values() if isinstance(value, str) for one in ID.findall(value)),
             *(one for values in case.known.values() for one in values)}
    return found | {digits for one in found for digits in re.findall(r"\d{4,}", one)}


def kind(number):
    return re.match(r"[A-Za-z]+", number)[0].upper()


def kinds(case):
    """How the numbers in the office's tables begin, such as PK or PU. Whatever begins in another way, such as a road or a hall, is nobody's."""
    found = set()
    for table in case.policy.tables:
        with suppress(Fault):
            found |= {kind(one) for row in case.sources.lines(table) if row for value in row.values() if isinstance(value, str) for one in ID.findall(value)}
    return found


def called(case):
    """What this customer is called: the words of their names that no other customer has."""
    def words(row):
        return {word.lower() for name, value in row.items() if CALLED.search(name) and isinstance(value, str) for word in re.findall(r"[^\W\d_]{4,}", value)}
    mine, others = set(), set()
    ours = {(table, at) for table, at, _ in own_rows(case)}
    known = {one for table, at, row in own_rows(case) for one in words(row)}
    for table, spec in case.policy.tables.items():
        with suppress(Fault):
            for at, row in enumerate(case.sources.lines(table), 1) if not spec.get("shared") else ():
                if row and (table, at) not in ours and not (words(row) and words(row) <= known):
                    others |= words(row)
    return known - others, others - known


def names(text, some):
    """True if a text has one of these names, also as “Ibsen's”, or as a part of an account's name, such as Potts for kpotts."""
    said = {word.lower() for word in re.findall(r"[^\W\d_]{4,}", text) if not word.islower()} | {word for word in re.findall(r"[^\W\d_]{6,}", text) if word.islower()}
    return any(word == name or word in name and len(word) > 4 or word.startswith(name) for word in said for name in some)


def collect(case):
    """What colleagues wrote about this order or this customer, and what they wrote lately about the office in general."""
    mine, used, (own, others), out = ids(case), kinds(case), called(case), []
    named = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, sorted(mine, key=len, reverse=True))) + r")(?![\w-])")
    since = str(date.fromisoformat(case.today) - timedelta(RECENT))
    for file in case.policy.notes:
        for at, text in entries(case.gate.records(file)) if file not in ABOUT else ():
            stamp = STAMP.search(text)
            when, theirs = moment(stamp[0]) if stamp else "", [one for one in ID.findall(text) if one not in mine and kind(one) in used]
            if named.search(text) or names(text, own):
                out.append(Note(f"{file}:{at}", when, text))
            elif not theirs and not names(text, others) and since <= when[:10] <= case.today:
                out.append(Note(f"{file}:{at}", when, text, office=True))
    for table, at, row in own_rows(case):
        public = {how["column"] for how in case.policy.tables[table].get("public", {}).values()}
        for column, value in row.items():
            if isinstance(value, str) and column not in public and len(value.split()) >= (3 if WRITTEN.search(column) else PROSE):
                on = f", which stands under `{column}` on a row of {case.policy.tables[table]['file']} ({shown(row, {column})[:300]})"
                out.append(Note(f"{case.policy.tables[table]['file']}:{at}", moment(stamp[0]) if (stamp := STAMP.match(value)) else newest(row), value, on=on))
    return out


def marks(case):
    """All that `collect` finds, by a mark of its words. So the host can tell later whether somebody has written something new, or changed a note,
    since these were read."""
    return {hashlib.sha256(" ".join(note.text.split()).encode()).hexdigest()[:20]: note for note in collect(case)}


def on_record(case):
    """Everything that the systems and the office's tables have on this order, one line each: (time, words). What only a copy says is left out,
    apart from what the office has added to it."""
    policy, out, seen = case.policy, [], []
    resources = {name: spec for name, spec in policy.sources().items() if name not in policy.tables}

    def items(name):
        for path in case.paths(name):
            with suppress(Fault):
                yield from (item for _, item in case.sources.resource(name, path))
    # The lists come first. A page of one thing mostly repeats what its list says.
    for name, spec in sorted(resources.items(), key=lambda one: not one[1].get("list")):
        system, _, resource = name.partition(".")
        clock = policy.systems[system].get("as_of")
        for item in items(name):
            bare = {field: value for field, value in item.items() if field != clock and not isinstance(value, (list, dict))}
            if len(bare) > 1 and not any(there == system and bare.items() <= other.items() for there, other in seen):
                seen.append((system, bare))
                out.append((newest(bare), f"{system}, {resource}: {shown(bare, {'order'})}"))
    for table, spec in policy.tables.items():
        with suppress(Fault):
            for _, row in case.sources.rows(table) if not spec.get("shared") else ():
                skip = set()
                if spec.get("copy_of"):
                    system = spec["copy_of"].partition(".")[0]
                    skip = {field for name in resources if name.partition(".")[0] == system for item in items(name) for field in item} - {spec.get("thing")}
                    # When a copy was made says nothing about the thing.
                    if not any(value is not None and not STAMP.fullmatch(str(value)) for column, value in row.items() if column not in {*skip, spec.get("thing"), spec.get("newest"), "order"}):
                        continue
                out.append((newest(row), f"office, {spec['file']}: {shown(row, skip)}"))
    return sorted(out)


def shown(row, skip=()):
    def cell(value):
        return moment(value) if isinstance(value, str) and len(value) > 10 and STAMP.fullmatch(value) else value
    return ", ".join(f"{name} {cell(value)}" for name, value in row.items() if value is not None and name not in skip and not isinstance(value, (list, dict)))


def sheets(case, topic, row):
    """What there is to fill in before this statement goes out: one sheet for each note, with everything on record before and after it."""
    values = case.gate.finished(topic, row, case.sources)["values"]
    says, following = (case.policy.said(row["conclusion"], case.order, values, part) for part in ("when", "next"))
    known, found = on_record(case), collect(case)
    general, out = [note for note in found if note.office], []
    for notes in [[note] for note in found if not note.office] + [general] * bool(general):
        at = min(note.at for note in notes)
        since = [(when, text) for when, text in known if at and when and later(when, at)]
        out.append({"topic": topic, "statement": row["conclusion"], "says": says, "next": following, "notes": [vars(note) for note in notes],
                    "before": [f"{when or 'no time'} | {text}" for when, text in known if (when, text) not in since], "after": [f"{when} | {text}" for when, text in since]})
    return out


def page(sheet, request, guide):
    """All that a session gets for one note."""
    office = sheet["notes"][0]["office"]
    lines = [f"N{n}: {note['text']}" if office else (note["text"] if STAMP.search(note["text"]) else f"{note['at']} | {note['text']}") for n, note in enumerate(sheet["notes"], 1)]
    title = "These notes are about the office in general and name no order. Most weeks, none of them has to do with this order:" if office else f"The note{sheet['notes'][0]['on']}:"
    since = "Everything on record after the note:\n" + "\n".join(sheet["after"]) if sheet["after"] else "Nothing has been recorded after the note."
    return PAGE.format(order=request["order"], today=request["today"], says=sheet["says"], next=sheet["next"], guide="\n".join(line for line in guide.splitlines() if line.strip()),
                       before="\n".join(sheet["before"]) or "Nothing.", note="\n".join([title, *lines]), since=since)


def form(sheet):
    """One field for each step. A model fills them in in the order of the alphabet, so the names have that order. It thinks before it says what the note is."""
    fields = {
        "a_words": ("The words of the note that say what happened or what is the matter, copied exactly.", None),
        "b_thoughts": ("Think it through, one or two short sentences for each: What happened, and to which thing, person or time? What is the worst that it can have led to? Do the note's own words or an entry after the note rule that out, and would "
                       "that entry be missing or different if the worst had happened? If nothing rules it out: would sentence 1 or 2 then be wrong for this customer, or let them down when they act on it, or is it a matter of its own?", None),
        "c_is": ("What this makes of the note. " + " ".join(f"{name}: {what}." for name, what in KINDS.items()), [*KINDS]),
        "d_proof": (f"Only for “{OVER}”: the words of the note or the one whole line after it that show it, copied exactly. Otherwise “nothing”.", None),
        "e_goes_wrong": (f"Only for “{OPEN}”: what goes wrong for the customer if they get the answer now and it ends badly, in one sentence. Otherwise “nothing”.", None),
        "f_find_out": (f"Only for “{OPEN}”: what a colleague has to ask, and whom. Otherwise “nothing”.", None)}
    if sheet["notes"][0]["office"]:
        fields = {"a_which": ("The one note that the answer depends on. “none” if none of them has to do with it, which is the usual case.", [*(f"N{n}" for n in range(1, len(sheet["notes"]) + 1)), "none"]), **fields}
    return {name: {"type": "string", "description": text, **({"enum": options} if options else {})} for name, (text, options) in fields.items()}


def verdict(sheet, given):
    """What the answers on a form come to: whether the note stops the answer, what a person has to find out and why it matters, or what shows that it is
    over. The session says what the note is. What it says is over has to be shown by words that stand there."""
    fields, text = form(sheet), " ".join(note["text"] for note in sheet["notes"])
    said = {name: " ".join(str(given.get(name) or "").split()) for name in fields}
    if said.get("a_which") == "none" and not copied(said["a_words"], text):
        return result("elsewhere")
    for name, how in fields.items():
        if "enum" in how and said[name] not in how["enum"]:
            raise ValueError(f"`{name}` takes one of: {', '.join(how['enum'])}.")
    if not copied(said["a_words"], text):
        raise ValueError("`a_words` has to be words from the note itself, letter by letter. Read the note again, and start from what it says.")
    if said["c_is"] == OVER:
        proof = said["d_proof"].strip(" .“”\"'")
        shown = proof if copied(proof, text) else next((line for line in sheet["after"] if same_line(proof, line)), "")
        if not shown:
            raise ValueError("If it is over, `d_proof` has to be words from the note or one line from after it that show it, letter by letter. If there are none, it isn't over.")
        if copied(said["a_words"], shown):
            # What was the matter is no sign that it is over.
            raise ValueError("`d_proof` repeats what was the matter. Copy only the words that show how it ended. If the note has none and no entry after it shows it, it isn't over.")
        return result(OVER, proof=shown)
    return result(OPEN, find_out=words(said["f_find_out"]), goes_wrong=words(said["e_goes_wrong"])) if said["c_is"] == OPEN else result(said["c_is"])


def result(what, find_out="", goes_wrong="", proof=""):
    return {"hold": what == OPEN, "is": what, "find_out": find_out, "goes_wrong": goes_wrong, "proof": proof}


def words(text):
    return "" if text.strip(" .“”\"'").lower() in ("", "nothing", "none") else text


def same_line(some, line):
    """True if somebody has copied this line, or a part of it. A session shortens a long one or drops a cell, so most of its words have to be there."""
    given, there = (re.findall(r"\w+", one.lower()) for one in (some, line))
    return copied(some, line) or len(given) > 7 and given[:4] == there[:4] and sum(word in there for word in given) / len(given) > .85


def copied(some, text):
    """True if these words stand in the text, whatever their capitals, marks and spaces."""
    some, text = (" ".join(re.findall(r"\w+", one.lower())) for one in (some, text))
    return len(some) > 2 and some in text


# A session, as one agent of the room's own OpenClaw. It has this one form and no shell.

def number_of(by):
    return READERS.index(by) // len(WHICH)


def sheet_of(room, number):
    return json.loads((room.root / f"sheet-{number}.json").read_text(encoding="utf-8"))


def tools(room, by):
    fields = form(sheet_of(room, number_of(by)))
    return [{"name": "hand_in", "description": "Hand in the form about this note.",
             "inputSchema": {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}}]


def submit(room, by, given):
    """What the form tool does. Nothing of this leaves the room as words. The program next to it hears what this reader makes of the note."""
    done, sheet = room.root / f"form-{by}.json", sheet_of(room, number_of(by))
    if done.exists():
        return {"status": "handed in", "next": "Stop here."}
    tries = room.root / f"tries-{by}"
    with tries.open("a") as count:
        count.write("x")
    try:
        said = verdict(sheet, given)
    except ValueError:
        if len(tries.read_text()) < CORRECTIONS:
            raise
        # A session that can't fill in its form has settled nothing.
        said = result(OPEN)
    part = done.with_suffix(".part")
    part.write_text(json.dumps({**said, "given": given}, ensure_ascii=False), encoding="utf-8")
    part.replace(done)
    return {"status": "handed in", "next": "Stop here."}


def forms(room, number):
    """What the readers of a note have handed in so far."""
    paths = [room.root / f"form-{READER}{number}{which}.json" for which in WHICH]
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths if path.exists()]


def together(said, lost=0):
    """What the readings of one note come to. One reader who finds something open is enough to stop the answer, and so is one who came to nothing. A
    ticket that waits costs a look, and a wrong promise can't be taken back."""
    side = [one for one in said if one["hold"]] or ([] if lost else said)
    # The words of whoever has the most to say about it: what to find out, or what shows that it is over.
    return next((one for one in side if one["find_out"] or one["proof"]), side[0] if side else {**result(OPEN), "given": None})


def read(room, sheets_):
    """Have the notes read, each on sheets of its own. Returns the numbers of the sheets that stop their statement. One that nobody could read stops
    it as well. Only general notes that name no order go by if there is no model to read them."""
    began, first = time.time(), len(list(room.root.glob("sheet-*.json")))
    numbers = range(first, first + len(sheets_))
    for number, sheet in zip(numbers, sheets_):
        (room.root / f"sheet-{number}.json").write_text(json.dumps(sheet, ensure_ascii=False), encoding="utf-8")
    # A laptop reads one page at a time.
    side_by_side, running, lost = 1 if room.small else SIDE_BY_SIDE, {}, dict.fromkeys(numbers, 0)
    waiting = [(number, which) for number in numbers if number < MOST for which in WHICH] if room.config.get("model") else []
    while waiting or running:
        while waiting and len(running) < side_by_side:
            number, which = waiting.pop(0)
            text = page(sheet_of(room, number), room.request, room.config.get("guide", ""))
            running[number, which] = room.sit(f"{READER}{number}{which}", text, ["room__hand_in"], seconds=LONGEST)
        time.sleep(0.05)
        for number, which in [one for one, sitting in running.items() if sitting.over()]:
            del running[number, which]
            lost[number] += not (room.root / f"form-{READER}{number}{which}.json").exists()
    stops = []
    for number, sheet in zip(numbers, sheets_):
        said = forms(room, number)
        if said or lost[number]:
            came = together(said, lost[number])
        else:
            came = {**result(OPEN if room.config.get("model") or not sheet["notes"][0]["office"] else "elsewhere"), "given": None}
        room.event("read", topic=sheet["topic"], statement=sheet["statement"], says=sheet["says"], notes=sheet["notes"], seconds=round(time.time() - began, 2), **came,
                   readings=[{"is": one["is"], "given": one["given"]} for one in said])
        stops += [number] * came["hold"]
    return stops
