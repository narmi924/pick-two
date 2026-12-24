"""A program in the investigator's place. It has the same records, the same systems and the same form, and no model.

It tries every statement of the maintainer's with every row it could rest on, and keeps the ones that the maintainer's own evidence
proves. Exactly one has to be left for each topic. Then it looks for signs that the matter is still open or that two sources disagree,
which no single piece of evidence shows. If there is one, a person answers.

`resolve` works everything out, `step` runs it in the records room. A business can add checks of its own, see demo/resolver.py."""

from contextlib import suppress
import http.client
import importlib.util
from itertools import product
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from picktwo import notes as colleagues
from picktwo.gate import Fault, Gate
from picktwo.policy import BLANK, INVESTIGATOR, OPINIONS, UNDECIDED, form as form_of, pattern

# These two explain the tables and the systems. They say nothing about an order.
ABOUT = {"SCHEMA.md", "SYSTEMS.md"}
# An order has a handful of things. With more than this something is wrong, and a person looks at it.
MANY = 60


class Case:
    """All there is to know about one order: its rows, everything the systems hold for it, and what the staff wrote about it."""

    def __init__(self, policy, request, records, system, reads=None):
        self.reads, self.policy, self.order, self.today, self.missing = reads, policy, request["order"], request["today"], {}
        # The gate's own code reads and judges here. The gate does it again on its side, with its own credentials.
        self.gate = Gate(policy, request, records=records, system=patient(system))
        self.sources = self.gate.sources()
        self.known = {}
        self.learn(request.get("named", ()))

    def rows(self, table):
        """The newest rows of this order in a table."""
        return [row for _, row in self.sources.rows(table)]

    def history(self, table):
        """All its rows, old ones as well."""
        return [row for row in self.sources.lines(table) if row and self.sources.mine(table, row)]

    def items(self, resource):
        """What a system has for this order under one resource, as far as the maintainer counts it."""
        return [item for _, item in self.sources.kept(resource, list(enumerate(self.everything(resource), 1)))]

    def everything(self, resource):
        """The same without the maintainer's `only`. An ID that only we know has no page there, see `unknown`."""
        spec, out = self.policy.source(resource), []
        for path in self.paths(resource):
            try:
                out += [item for _, item in self.sources.resource(resource, path)]
            except Fault:
                if all(variable == "order" or variable in spec.get("with", {}) for variable in BLANK.findall(spec["path"])):
                    raise
        return out

    def page(self, resource, **ids):
        """What a system has under one ID."""
        return [item for _, item in self.sources.resource(resource, page(self.policy.source(resource), ids))]

    def paths(self, resource):
        """Where a system has something about this order: under its number, and under each ID that belongs to it."""
        spec = self.policy.source(resource)
        names = BLANK.findall(spec["path"])
        return [page(spec, dict(zip(names, values))) for values in product(*(sorted(self.options(spec, name)) for name in names))]

    def options(self, spec, variable):
        link = spec.get("with", {}).get(variable)
        return {self.order} if variable == "order" else set(map(str, self.sources.values(link))) if link else self.known.get(variable, set())

    def learn(self, named):
        """Find the IDs of everything that belongs to this order, wherever one of them turns up first."""
        resources = [name for name in self.policy.sources() if name not in self.policy.tables]
        wanted = {variable for name in resources for variable in BLANK.findall(self.policy.source(name)["path"])} - {"order"}

        def note(row):
            for column in wanted & set(row):
                if row[column] is not None:
                    self.known.setdefault(column, set()).add(str(row[column]))
        for table, spec in self.policy.tables.items():
            with suppress(Fault):
                for row in self.history(table) if not spec.get("shared") else ():
                    note(row)
        # What the customer names can be somebody else's. Its page says whose it is.
        for name in resources:
            spec, variables = self.policy.source(name), BLANK.findall(self.policy.source(name)["path"])
            for one in named if len(variables) == 1 and variables[0] in spec.get("public", {}) else ():
                if re.fullmatch(form_of(self.policy, spec, variables[0]), one) and one not in self.known.get(variables[0], ()):
                    with suppress(Fault):
                        self.sources.resource(name, page(spec, {variables[0]: one}))
                        note({variables[0]: one})
        asked = set()
        while todo := [(name, path) for name in resources for path in self.paths(name) if (name, path) not in asked]:
            if len(asked) + len(todo) > MANY:
                raise Fault("too_many")
            for name, path in todo:
                asked.add((name, path))
                try:
                    for _, item in self.sources.resource(name, path):
                        note(item)
                except Fault as fault:
                    self.missing[name, path] = str(fault)


def pages(policy, request, records, system, case=None):
    """Every address under which a system can have something about this order, by resource: with its number, and with the IDs of whatever belongs
    to it. The host writes them out before the room is locked. An ID that is only right in its form can be of any length, and somebody in there
    could spell a sentence with it."""
    out = {name: [] for name in policy.sources() if name not in policy.tables}
    with suppress(Fault):
        case = case or Case(policy, request, records, system)
    for name in out:
        spec = policy.source(name)
        with suppress(Fault):
            found = case.paths(name) if case else [page(spec, {"order": request["order"]})] * (set(BLANK.findall(spec["path"])) <= {"order"})
            out[name] = sorted({path for path in found if re.fullmatch(pattern(policy, spec, request["order"]), path) and re.fullmatch(r"(?:/[\w.-]+)+", path)})
    for system in policy.systems:
        first, *others = [name for name in out if name.partition(".")[0] == system]
        if not any(out[name] for name in (first, *others)):
            # A system without anything about this order gets one address that has nothing either.
            out[first] = [BLANK.sub(request["order"], policy.source(first)["path"])]
    return out


def patient(system):
    """The same reader, with two more tries in all for a system that doesn't answer. A connection can drop, and a system can be down."""
    left = {}

    def ask(name, path):
        while True:
            try:
                status, value = system(name, path)
            except (OSError, RuntimeError, ValueError, http.client.HTTPException):
                status, value = 0, None
            if status and status < 500 or not left.setdefault(name, 2):
                return status, value
            left[name] -= 1
            time.sleep(1)
    return ask


def page(spec, values):
    return BLANK.sub(lambda variable: str(values.get(variable[1])), spec["path"])


def proven(case, topic):
    """Every statement that the declared evidence proves, by what the customer would read: (statement, values) → the rows for the form."""
    found, why = {}, {}
    for name in case.policy.topics[topic]["facts"]:
        roles = case.policy.facts[name]["rows"]
        for chosen in product(*(pointers(case, sources) for sources in roles.values())):
            row = {"conclusion": name, "open": False, "rows": dict(zip(roles, chosen))}
            try:
                done = case.gate.finished(topic, row, case.sources)
            except Fault as fault:
                why[name] = str(fault)
            else:
                found.setdefault((name, json.dumps(done["values"], sort_keys=True)), []).append(row)
    return found, why


def pointers(case, sources):
    """Every row and every resource of this order that may stand behind a statement. The office's own rows come first."""
    out = []
    for name in sources:
        with suppress(Fault):
            if name in case.policy.tables:
                out += [{"table": name, "line": at} for at, _ in case.sources.rows(name)]
                continue
            system, listed = name.partition(".")[0], case.policy.source(name).get("list")
            for path in case.paths(name):
                with suppress(Fault):
                    out += [{"system": system, "path": path, **({"item": at} if listed else {})} for at, _ in case.sources.resource(name, path)]
    return out


# Signs that a proven statement can still be wrong. They hold a ticket and never answer one.

def used(policy, topic):
    """The systems and tables that this topic's evidence comes from."""
    def named(need):
        inner = [one for option in need.get("any", ()) for one in named(option)]
        return [*inner, *([need["in"]] if "in" in need else []), *([need["covers"]["in"]] if "covers" in need else [])]
    facts = [policy.facts[name] for name in policy.topics[topic]["facts"]]
    return {one for fact in facts for one in [*(where for need in fact["needs"] for where in named(need)), *(one for sources in fact["rows"].values() for one in sources)]}


def two_faced(case, topic):
    """A system says one thing in its list and another on the page of the item, or it has a page for something that isn't in its list."""
    for system in sorted({name.partition(".")[0] for name in used(case.policy, topic)} - set(case.policy.tables)):
        resources, clock = case.policy.systems[system]["resources"], case.policy.systems[system].get("as_of")
        lists = [(spec, case.everything(f"{system}.{name}")) for name, spec in resources.items() if spec.get("list")]
        for name, spec in resources.items():
            if spec.get("list") or not set(BLANK.findall(spec["path"])) <= set(case.known):
                continue
            for path in case.paths(f"{system}.{name}"):
                with suppress(Fault):
                    (_, item), = case.sources.resource(f"{system}.{name}", path)
                    item = {field: value for field, value in item.items() if field != clock}
                    # The same ID and no field that the page doesn't have make it the same thing.
                    listed = [one for _, items in lists for one in items if set(one) <= set(item) and page(spec, one) == path]
                    of_its_kind = spec.get("public") and any(other.get("public") == spec["public"] for other, _ in lists)
                    if any(item[field] != value for one in listed for field, value in one.items()) or not listed and of_its_kind:
                        yield f"two_faced:{system}.{name}"


def ahead(case, topic):
    """The office's copy of a thing carries a later number than the system it was copied from. Then the system is the one that is behind."""
    for table in sorted(used(case.policy, topic) & set(case.policy.tables)):
        spec = case.policy.source(table)
        column = spec.get("newest")
        if spec.get("copy_of") and column:
            there = [item.get(column) for item in case.items(spec["copy_of"]) if type(item.get(column)) is int]
            here = [row.get(column) for row in case.rows(table) if type(row.get(column)) is int]
            if there and here and max(here) > max(there):
                yield f"ahead:{table}"


def unknown(case, topic):
    """The office's copy says a thing is alive, and the system it was copied from has never heard of it."""
    for table in sorted(used(case.policy, topic) & set(case.policy.tables)):
        spec = case.policy.source(table)
        if not spec.get("copy_of") or not spec.get("states"):
            continue
        original = case.policy.source(spec["copy_of"])
        for row in case.rows(table):
            if row.get(spec["states"]["field"]) in spec["states"]["live"] and (spec["copy_of"], page(original, row)) in case.missing:
                yield f"unknown:{table}"


# How people write that something isn't settled. Words like "asked" are in half of all notes, so they don't count.
OPEN = re.compile("|".join((
    r"\bun(?:clear|resolved|settled|decided|confirmed|certain|answered|known)\b", r"\b(?:pending|awaiting|outstanding|disputed)\b",
    r"\bnot (?:yet )?(?:sure|clear|certain|decided|settled|confirmed|known|resolved|answered|checked|final)\b", r"\bnobody (?:knows|has|can|could)\b",
    r"\bno (?:answer|reply|decision|result|confirmation|word|news)\b", r"\b(?:hasn't|haven't|has not|have not|didn't|did not|can't|cannot|won't) [^.;]{0,20}?"
    r"\b(?:answer|repl|confirm|decid|settl|check|compar|enter|tell|find|match)\w*", r"\bwait(?:ing|s)? (?:for|on|until)\b", r"\buntil (?:we|they|somebody|someone|I)\b",
    r"\b(?:hold|holding) (?:off|this|it|the reply)\b|\bon hold\b", r"(?<!we )(?<!they )(?<!i )\bdo(?:n't| not) (?:tell|promise|confirm|answer|say|send|release)\b",
    r"\b(?:to|must|should|needs? to|has to|have to|will) (?:be )?(?:check|decide|confirm|look into|sort|clear up|compare|find out|chase|investigate)\w*",
    r"\b(?:looking|look) into\b", r"\b(?:doesn't|don't|does not|do not|didn't) (?:match|agree|add up)\b", r"\b(?:contradict|disagree|mismatch|conflict)\w*",
    r"\bwhich (?:one )?is (?:right|true|correct)\b", r"\bfollow(?:ing)? up\b|\bto do\b|\bstill (?:open|missing|unclear|has to|have to|needs?)\b", r"\?")), re.I)
STAMP = re.compile(r"20\d\d-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d)?)?")
# Words that every business uses about everything.
COMMON = set("""a about active add after again ago all already also an and another any anything are as at available be because been before being between both but by can can't
cancel cancelled change check coming confirmed could currently date day did do does doesn't don don't done down during each earlier either end ended every everything few first
for from full get gets give given gives go goes had has have having here hour hours how however if in into is isn isn't it its itself just keep know known last late later
least less like list long longer lost made make many may might more most much must my need needed needs new next no none not nothing now number of off on once one only or
other our out over own part please possible ready really right same see seem set should since so some soon still such sure taken than that the their them then there these
they thing this those through time to today together too two under unless until up us use used valid very wait want was way we week well were what when where whether which
while who whom whose why will with without work working would year yes yet you your yourself doesn""".split())


def notes(case):
    """What the staff wrote about this order: notes that name it or one of its things, each with its time."""
    ids = {case.order, *(one for column, values in case.known.items() if column not in shared(case.policy) for one in values)}
    named = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, sorted(ids, key=len, reverse=True))) + r")(?![\w-])")
    for file in case.policy.notes:
        if file not in ABOUT:
            for line in case.gate.records(file).splitlines():
                if named.search(line):
                    stamp = STAMP.search(line)
                    yield stamp[0].replace(" ", "T") if stamp else "", line[stamp.end():] if stamp else line


def cells(case):
    """The free text on the order's own rows, each with the last time on its row."""
    for table, spec in case.policy.tables.items():
        with suppress(Fault):
            for row in case.rows(table) if not spec.get("shared") else ():
                at = max((value for value in row.values() if isinstance(value, str) and STAMP.fullmatch(value)), default="")
                yield from ((at, value) for value in row.values() if isinstance(value, str) and len(value.split()) > 2)


def shared(policy):
    """Columns that lead to a customer and not to an order, such as an account number. A note about those can be about anything."""
    return {column for spec in policy.sources().values() if isinstance(spec.get("order"), dict) for column, link in spec["order"].items()
            if isinstance(policy.source(link.partition(".")[0])["order"], str) and not policy.source(link.partition(".")[0]).get("thing")}


def words(policy, topic):
    """What people call the things of a topic, taken from the maintainer's sentences."""
    text = " ".join([topic, policy.topics[topic]["question"], *(policy.facts[name]["when"] + " " + policy.facts[name]["next"] for name in policy.topics[topic]["facts"])])
    return {stem(word) for word in re.findall(r"[a-z]{3,}", BLANK.sub(" ", text).lower())} - {stem(word) for word in COMMON}


def stem(word):
    return re.sub(r"(?:ing|ed|es|s|e)$", "", word) if len(word) > 4 else word


def last_change(case, topic):
    """When the systems behind a topic last changed something about this order."""
    latest = ""
    for system in {name.partition(".")[0] for name in used(case.policy, topic)} - set(case.policy.tables):
        clock = case.policy.systems[system].get("as_of")
        for item in (item for name in case.policy.systems[system]["resources"] for item in case.items(f"{system}.{name}")):
            latest = max([latest, *(value for field, value in item.items() if field != clock and isinstance(value, str) and "T" in value
                                    and STAMP.fullmatch(value) and value[:10] <= case.today)])
    return latest


def left_open(case, topic):
    """Somebody wrote that a matter of this topic isn't settled, and the systems haven't changed since."""
    written, fresh = list(notes(case)), last_change(case, topic)
    written, on_rows = ([text for at, text in some if not at or at[:16] >= fresh[:16]] for some in (written, cells(case)))
    if any(unsettled(case.policy, topic, text) for text in (*written, *on_rows)) or case.reads and written and case.reads(topic, written):
        yield "left_open:remark"


def unsettled(policy, topic, text):
    """True if a remark is about this topic, by its words or by an ID, and says that something is open."""
    ids = {how["form"] for name in used(policy, topic) for how in policy.source(name).get("public", {}).values() if re.match("[A-Z]", how["form"])}
    said = {stem(word) for word in re.findall(r"[a-z]{3,}", text.lower())}
    return bool(OPEN.search(text) and (said & words(policy, topic) or any(re.search(form, text) for form in ids)))


SIGNS = (two_faced, ahead, unknown, left_open)


def resolve(policy, request, records, system, checks=None, reads=None):
    """What to hand in for each topic, and why. `records(file)` gives a text, `system(name, path)` a status and an object.
    `checks` are the business's own signs: topic → a function that takes the case and the proven statement and yields
    reasons to hold it. `reads(topic, notes)` gives those notes by the staff that say the topic isn't settled. A word list
    misses most of them, so this is the one place where a model may help. Without it only the word list counts."""
    try:
        case = Case(policy, request, records, system, reads)
    except Fault as fault:
        return {topic: {"rows": None, "why": [str(fault)]} for topic in request["topics"]}
    return weigh(case, request["topics"], checks)


def weigh(case, topics, checks=None, signs_of=SIGNS):
    """What the evidence proves for each topic, and which signs speak against it."""
    out = {}
    for topic in topics:
        found, why = proven(case, topic)
        if len(found) != 1:
            out[topic] = {"rows": None, "why": ["several:" + ",".join(sorted({name for name, _ in found}))] if found else [f"{name}:{reason}" for name, reason in why.items()]}
            continue
        (said, _), = found
        signs = []
        for sign in (*signs_of, *([lambda case, topic: checks[topic](case, said)] if topic in (checks or {}) else [])):
            try:
                signs += sign(case, topic)
            except Fault as fault:
                signs.append(str(fault))
            except (LookupError, TypeError, ValueError, AttributeError, OSError, RuntimeError, http.client.HTTPException) as exc:
                # A check that trips over something has met what its author didn't expect. That is a reason to hold as well.
                signs.append(f"check_failed:{type(exc).__name__}")
        out[topic] = {"rows": None if signs else next(iter(found.values())), "why": sorted(set(signs))}
    return out


def form(by, result, topics=None):
    """A form for the gate. The two opinions may only point to the office's own rows, so what those don't have stays open there."""
    def fits(row):
        return by == INVESTIGATOR or all("table" in pointer for pointer in row["rows"].values())
    # A statement that a colleague's note speaks against is handed in as open. The gate proves it all the same, and then it is good for a draft.
    chosen = {topic: next(({**row, "open": bool(one.get("stopped"))} for row in one["rows"] or () if fits(row)), None) for topic, one in result.items() if topics is None or topic in topics}
    return {"by": by, "topics": {topic: row or {"conclusion": UNDECIDED, "open": True, "rows": {}} for topic, row in chosen.items()}}


def nothing(topics):
    return {topic: {"rows": None, "why": []} for topic in topics}


def leave_open(post, topics):
    """The part of the two opinions, when nobody reads. The gate opens the systems only after it has heard both."""
    return [post(form(by, nothing(topics))) for by in OPINIONS][-1]


def settle(post, work):
    """The investigator's part. `work()` resolves with the systems open, `post(form)` returns the gate's answer."""
    result = work()
    for _ in range(2):
        answer = post(form(INVESTIGATOR, result))
        if answer["status"] != "again":
            return answer, result
        # Something changed while the program was looking.
        result = work()
    return post(form(INVESTIGATOR, nothing(result))), result


def look(room, checks=None):
    """Find what the evidence proves, without a model, and everything that colleagues wrote and that has to be read before it goes out."""
    system, asked = asking(room)
    try:
        case = Case(room.policy, room.request, room.read, system)
    except Fault as fault:
        return {topic: {"rows": None, "why": [str(fault)]} for topic in room.request["topics"]}, [], asked
    result = weigh(case, room.request["topics"], checks, SIGNS[:-1])
    try:
        sheets = [sheet for topic, one in result.items() if one["rows"] for sheet in colleagues.sheets(case, topic, one["rows"][0])]
    except (Fault, OSError, ValueError, TypeError, AttributeError) as exc:
        # If the notes can't be read as they are, nobody knows what stands in them.
        return {topic: {"rows": None, "why": [f"notes_unreadable:{type(exc).__name__}"]} for topic in result}, [], asked
    return result, sheets, asked


def judge(room, result, sheets):
    """Have the notes read. What one of them speaks against stays open."""
    stops = colleagues.read(room, sheets)
    first = len(list(room.root.glob("sheet-*.json"))) - len(sheets)
    for number in stops:
        result[sheets[number - first]["topic"]].setdefault("stopped", []).append(number)
    return result


def asking(room):
    """How the program asks the systems from in here, and the list of what it asked."""
    asked = []

    def system(service, path):
        asked.append(path)
        status, body = room.get(service, room.config["systems"][service] + path)
        with suppress(ValueError):
            return status, json.loads(body)
        return status, {}
    return system, asked


def step(room, name, checks=None, model=True):
    """What the host starts in the records room: `leave_open`, then `settle` once the systems are open. The answer has no record content.
    With `model`, the room's own short question about the staff's notes is asked as well. Everything else is the program's."""
    from picktwo import room as the_room
    began, (system, asked) = time.time(), asking(room)

    def reads(topic, written):
        return the_room.unsettled(room.config["model"], room.policy.topics[topic]["question"], room.request["order"], [f"note: {text}" for text in written])
    if name == "leave_open":
        return {"status": leave_open(room.hand_in, room.request["topics"])["status"], "seconds": round(time.time() - began, 2)}
    if name in ("look", "judge"):
        kept = room.root / "found.json"
    if name == "look":
        # The host hears how many notes there are, so that it waits for OpenClaw only if there is something to read.
        result, sheets, asked = look(room, checks)
        kept.write_text(json.dumps([result, sheets], ensure_ascii=False), encoding="utf-8")
        return {"status": "found", "notes": len(sheets), "asked": len(asked), "seconds": round(time.time() - began, 2), "why": {topic: one["why"] for topic, one in result.items()}}
    if name == "judge":
        def work():
            # What `look` found counts once. If the gate sees something else a moment later, the program looks again from the start.
            result, sheets = json.loads(kept.read_text(encoding="utf-8")) if kept.exists() else look(room, checks)[:2]
            kept.unlink(missing_ok=True)
            return judge(room, result, sheets)
        answer, result = settle(room.hand_in, work)
        return {"status": answer["status"], "seconds": round(time.time() - began, 2), "stopped by": sum(len(one.get("stopped", ())) for one in result.values())}
    answer, result = settle(room.hand_in, lambda: resolve(room.policy, room.request, room.read, system, checks, reads if model and room.config.get("model") else None))
    done = {"status": answer["status"], "seconds": round(time.time() - began, 2), "asked": len(asked), "why": {topic: one["why"] for topic, one in result.items()}}
    room.event("resolved", **done)
    return done


def own_checks(path):
    """The business's own checks from a file such as demo/resolver.py."""
    spec = importlib.util.spec_from_file_location("own_checks", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CHECKS


if __name__ == "__main__":
    from picktwo.room import Room
    told, name, *given = sys.argv[1:]
    here = Room(json.loads(told if told.lstrip().startswith("{") else Path(told).read_text(encoding="utf-8")))
    print(json.dumps(step(here, name, own_checks(given[0]) if given else None, model="no-model" not in given)))
