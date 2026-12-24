"""The gate between the records room and the front desk. It runs on the maintainer's side and trusts nothing the room sends.

A form names a statement and points to rows. The gate reads those rows and the systems behind them itself, checks that they belong to
this order and are the newest, copies the public cells, and looks up what the maintainer said has to be true before that statement goes
out. Two sessions that agree can share a mistake, so their agreement alone releases nothing. What can't be shown is held."""

from datetime import date, timedelta
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from threading import Lock, Thread

from .policy import BLANK, INVESTIGATOR, OPINIONS, UNRESOLVED, canonical, form_fault, pattern, schema

LARGEST = 4096
# How often each session may hand in a form, counting the ones that come back.
TRIES = 5


class Fault(Exception):
    """A reason, as a code from this file and the maintainer's own name for the source. It never quotes a record."""


class Sources:
    """The records and systems as the gate reads them. Everything is read once per decision, at the time of that decision."""

    def __init__(self, policy, order, today, records, system):
        self.policy, self.order, self.today = policy, order, today
        self.fetch, self.ask, self.files, self.answers = records, system, {}, {}

    def lines(self, name):
        file = self.policy.tables[name]["file"]
        if file not in self.files:
            try:
                rows = [json.loads(line) if line.strip() else None for line in self.fetch(file).splitlines()]
                self.files[file] = [row if isinstance(row, dict) else None for row in rows]
            except (OSError, ValueError, KeyError, RuntimeError):
                raise Fault(f"unavailable:{name}") from None
        return self.files[file]

    def values(self, link):
        """What a column of another table says for this order, going by its newest rows."""
        name, _, column = link.partition(".")
        return {row[column] for _, row in self.rows(name) if row.get(column) is not None}

    def mine(self, name, row, around=None):
        """True if a row, or a resource, belongs to this order. An item of a list may leave that to what is around it."""
        if self.policy.source(name).get("shared"):
            return True
        owner = self.policy.source(name)["order"]
        whole = {**(around or {}), **row}
        if isinstance(owner, str):
            return whole.get(owner) == self.order
        return all(whole.get(column) in self.values(link) for column, link in owner.items())

    def newest(self, name, rows):
        """The last state of each thing. Two last states that differ are a contradiction, and nobody picks one here."""
        thing, order = (self.policy.source(name).get(part) for part in ("thing", "newest"))
        if not thing:
            return rows
        last = {}
        for at, row in rows:
            before = last.get(row.get(thing))
            if before is None or order and later(row.get(order), before[1].get(order)):
                last[row.get(thing)] = (at, row)
            elif row != before[1] and (not order or row.get(order) == before[1].get(order)):
                raise Fault(f"contradictory:{name}")
        return sorted(last.values(), key=lambda found: found[0])

    def rows(self, name):
        """The newest rows of a table that belong to this order, each with its line."""
        return self.newest(name, self.kept(name, [(at, row) for at, row in enumerate(self.lines(name), 1) if row and self.mine(name, row)]))

    def kept(self, name, rows):
        """A source can be about one kind of row only, such as the parcels that go to the customer and not the ones that carry a repair back."""
        only = self.policy.source(name).get("only")
        return [(at, row) for at, row in rows if matches(row, only, self.today)] if only else rows

    def resource(self, name, path):
        """What a system says now at this path: the object itself, or each item of its list."""
        spec, (system, _, _) = self.policy.source(name), name.partition(".")
        if (system, path) not in self.answers:
            try:
                status, value = self.ask(system, path)
            except (OSError, ValueError, RuntimeError):
                status, value = 0, None
            self.answers[system, path] = value if status == 200 and isinstance(value, dict) else None
        value = self.answers[system, path]
        if value is None:
            raise Fault(f"unavailable:{name}")
        clock = self.policy.systems[system].get("as_of")
        if clock and str(value.get(clock) or "")[:10] < self.today:
            raise Fault(f"stale:{name}")
        if any(value.get(sign) for sign in ("truncated", "has_more", "next", "partial")):
            raise Fault(f"incomplete:{name}")
        listed = spec.get("list")
        found = value.get(listed) if listed else [value]
        if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
            raise Fault(f"unavailable:{name}")
        around = {key: inner for key, inner in value.items() if key != listed} if listed else None
        # An empty list still has to say whose it is.
        if not all(self.mine(name, item, around) for item in found or [{}]):
            raise Fault(f"not_yours:{name}")
        return list(enumerate(found, 1))

    def paths(self, name, picked):
        """Where to look for a source of proof. An ID comes from the order's own rows or from the rows the form points to."""
        spec = self.policy.source(name)
        known = {name: str(cell) for _, _, row, shown in picked.values() for name, cell in {**row, **public_cells(row, shown)}.items() if cell is not None}
        out = [spec["path"]]
        for variable in BLANK.findall(spec["path"]):
            link = spec.get("with", {}).get(variable)
            options = [self.order] if variable == "order" else sorted(map(str, self.values(link))) if link else [known[variable]] if variable in known else []
            if not options or len(options) > 8:
                raise Fault(f"unavailable:{name}")
            out = [path.replace("{%s}" % variable, option) for path in out for option in options]
        if not all(re.fullmatch(pattern(self.policy, spec, self.order), path) for path in out):
            raise Fault(f"unavailable:{name}")
        return out

    def agree(self, name, path):
        """A page of a system has to say what the system's own lists say about the same thing. If they differ, nobody picks one here."""
        (system, _, _), spec, (_, page) = name.partition("."), self.policy.source(name), self.resource(name, path)[0]
        for other, listed in self.policy.systems[system]["resources"].items():
            if listed.get("list") and set(BLANK.findall(listed["path"])) <= {"order", *listed.get("with", {})}:
                for where in self.paths(f"{system}.{other}", {}):
                    for _, item in self.resource(f"{system}.{other}", where):
                        here = BLANK.sub(lambda part: str(item.get(part[1])), spec["path"])
                        if here == path and set(item) <= set(page) and any(page[field] != value for field, value in item.items()):
                            raise Fault(f"contradictory:{name}")

    def items(self, name, picked):
        """Everything a source of proof has for this order."""
        if name in self.policy.tables:
            return self.rows(name)
        found = self.kept(name, [item for path in self.paths(name, picked) for item in self.resource(name, path)])
        return self.newest(name, found) if self.policy.source(name).get("thing") else found


def named(needs):
    """The cells of its own rows that a statement is compared with, such as keep.collect_point."""
    for need in needs:
        yield from named(need.get("any", ()))
        yield from need.get("earlier", ())
        yield from (options["same_as"] for part in ("has", "lacks") for options in need.get(part, {}).values() if isinstance(options, dict) and "same_as" in options)


def later(one, other):
    """True if a sequence number, a date or a time comes after another."""
    if type(one) is type(other) and isinstance(one, (int, float, str)):
        return one > other
    return False


def public_cells(row, shown):
    """The cells a customer may see. Of a time stamp, that can be the day alone."""
    def cell(how):
        value = row.get(how["column"])
        return value[:how["first"]] if "first" in how and isinstance(value, str) else value
    return {name: cell(how) for name, how in shown.items()}


def edge(words, today):
    """`today`, or a day before it such as `today-14`. Anything else is no day, and then nothing matches."""
    found = re.fullmatch(r"today(?:-(\d{1,3}))?", str(words))
    return str(date.fromisoformat(today) - timedelta(int(found[1] or 0))) if found else ""


def matches(item, wanted, today, picked=None):
    """True if each field has one of the values listed for it, is the same as in a row the form points to, or lies on the right side of a day."""
    def fits(value, options):
        if isinstance(options, dict) and "same_as" in options:
            role, _, column = options["same_as"].partition(".")
            return value is not None and value == picked[role][2].get(column)
        if isinstance(options, dict):
            day = edge(options.get("on_or_after", options.get("before")), today)
            return isinstance(value, str) and bool(day) and (value[:10] >= day if "on_or_after" in options else value[:10] < day)
        return any(value == option and type(value) is type(option) for option in options)
    return all(fits(item.get(field), options) for field, options in wanted.items())


class Release:
    """What the front desk gets: for each topic a statement of the maintainer's, the cells for its blanks and the fields that were asked for."""

    def __init__(self, run, order, topics, by):
        self.run, self.order, self.topics, self.by, self.state = run, order, topics, by, "released"
        self.digest = hashlib.sha256(json.dumps([run, order, topics], sort_keys=True).encode()).hexdigest()


class Gate:
    def __init__(self, policy, request, *, records, system=None, fields=None, pages=None, run="", emit=lambda *_, **__: None):
        """`request` is all the room knows about the ticket. `records(file)` and `system(name, path)` read with the host's own credentials.
        `fields` are the extra cells that the front desk asked for. The room never hears about them. `pages` has every address that a form may
        point to."""
        self.policy, self.request, self.fields, self.run, self.emit = policy, request, fields or {}, run, emit
        self.shape = schema(policy, request["topics"], request["order"], pages)
        self.records, self.system = records, None if policy.records_only else system
        self.state, self.release, self.port, self.server, self.lock = "opinions", None, None, None, Lock()
        self.forms, self.tries, self.settled, self.rows = {}, {}, {}, {}
        # What is proven while a colleague's note speaks against it. It is good for a draft, and only a person can send that.
        self.waiting, self.draft = {}, None
        self.open = {topic: [] for topic in request["topics"]}

    def sources(self):
        return Sources(self.policy, self.request["order"], self.request["today"], self.records, self.system)

    def pick(self, topic, row, sources):
        """The rows a form points to, checked against this order's own tables: role → (source, line, row, public columns)."""
        picked = {}
        for role, pointer in row["rows"].items():
            if "table" in pointer:
                name = pointer["table"]
                lines = sources.lines(name)
                found = lines[pointer["line"] - 1] if pointer["line"] <= len(lines) else None
                if not found:
                    raise Fault("no_such_row")
                if not sources.mine(name, found):
                    raise Fault("not_yours")
                if pointer["line"] not in [at for at, _ in sources.rows(name)]:
                    raise Fault("not_newest")
                picked[role] = name, pointer["line"], found, self.policy.tables[name]["public"]
            else:
                name = next(name for name, how in self.shape["topics"][topic][row["conclusion"]][role]["resources"].items()
                            if name.partition(".")[0] == pointer["system"] and re.fullmatch(how["path"], pointer["path"]))
                found = dict(sources.resource(name, pointer["path"])).get(pointer.get("item", 1))
                if not found:
                    raise Fault("no_such_row")
                picked[role] = name, (pointer["path"], pointer.get("item", 1)), found, self.policy.source(name)["public"]
        if len({(name, at) for name, at, _, _ in picked.values()}) < len(picked):
            raise Fault("same_row_twice")
        return picked

    def fill(self, topic, row, picked):
        """The values for the statement's blanks and the fields the front desk asked for, copied from those rows."""
        fact, values, extra = self.policy.facts[row["conclusion"]], {}, {}

        def cell(role, public):
            _, _, found, shown = picked[role]
            value = public_cells(found, shown)[public]
            return str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) and re.fullmatch(shown[public]["form"], str(value)) else None
        for blank, where in fact["blanks"].items():
            values[blank] = cell(*where.split("."))
            if values[blank] is None:
                raise Fault("empty_slot")
        for role, wanted in fact.get("requires", {}).items():
            _, _, found, shown = picked[role]
            if not matches({**found, **public_cells(found, shown)}, wanted, self.request["today"]):
                raise Fault("condition")
        for field in self.fields.get(topic, ()):
            for role in picked:
                if field in picked[role][3] and (value := cell(role, field)) is not None:
                    extra[field if len(picked) == 1 else f"{field} ({role})"] = value
        return {"conclusion": row["conclusion"], "values": values, "fields": extra}

    def prove(self, name, picked, sources):
        """Look up what has to be true before this statement goes out. The first thing that isn't shown stops it."""
        fact, today = self.policy.facts[name], self.request["today"]
        for source, _, row, shown in picked.values():
            # A row of a copy counts only as long as the original still says the same, in every cell that matters here.
            original, here = self.policy.source(source).get("copy_of"), {"row": (source, 0, row, shown)}
            if original:
                there = [item for _, item in sources.items(original, here)]
                if not any(self.alike(source, row, original, item, fact) for item in there):
                    raise Fault(f"stale:{source}")
            page = original or source
            if page not in self.policy.tables and not self.policy.source(page).get("list"):
                for path in sources.paths(page, here):
                    sources.agree(page, path)
        for need in fact["needs"]:
            self.look(need, picked, sources, today)

    def look(self, need, picked, sources, today):
        """One thing that has to be true, read at its source."""
        if "any" in need:
            why = None
            for option in need["any"]:
                try:
                    return self.look(option, picked, sources, today)
                except Fault as fault:
                    why = why or fault
            raise why
        if "earlier" in need:
            one, other = (picked[role][2].get(column) for role, _, column in (cell.partition(".") for cell in need["earlier"]))
            if not later(other, one):
                raise Fault("condition")
            return
        where, spec = need["in"], self.policy.source(need["in"])
        items = [item for _, item in sources.items(where, picked)]

        def some(wanted):
            return any(matches(item, wanted, today, picked) for item in items)
        if "live" in need:
            states = spec["states"]
            kinds = [[value in states[side] for side in ("live", "ended")] for value in (item.get(states["field"]) for item in items)]
            if not all(map(any, kinds)):
                raise Fault(f"unsettled:{where}")
            live = [item for item, (alive, _) in zip(items, kinds) if alive]
            if len(live) != need["live"] or need.get("is") and not self.same(need["is"], live, spec, picked):
                raise Fault(f"contradicted:{where}")
        elif "covers" in need:
            # What one source has finished, the other has to know as well. Otherwise the two contradict each other.
            other = need["covers"]
            rows = [row for _, row in sources.items(other["in"], picked) if matches(row, other.get("where", {}), today, picked)]
            if {row.get(other["by"]) for row in rows} - {item.get(other["by"]) for item in items}:
                raise Fault(f"contradicted:{other['in']}")
        elif not some(need["has"]) if "has" in need else some(need["lacks"]):
            raise Fault(f"contradicted:{where}")

    def alike(self, copy, row, original, item, fact):
        """True if the office's copy and the original agree: in the cells a customer may see, in the state, and in whatever the statement
        asks of the row."""
        specs = self.policy.source(copy), self.policy.source(original)
        mine, theirs = ({**one, **public_cells(one, spec["public"])} for one, spec in zip((row, item), specs))
        cells = {*specs[0]["public"], *(spec["states"]["field"] for spec in specs if spec.get("states")), *(name for wanted in fact.get("requires", {}).values() for name in wanted),
                 *(cell.partition(".")[2] for cell in named(fact["needs"]))}
        return all(mine[cell] == theirs[cell] for cell in cells if cell in mine and cell in theirs)

    @staticmethod
    def same(roles, live, spec, picked):
        """True if the live things are exactly the ones the form points to, cell by cell where both show the same."""
        left = [public_cells(item, spec["public"]) for item in live]
        for role in roles:
            mine = public_cells(picked[role][2], picked[role][3])
            found = next((item for item in left if (both := set(item) & set(mine)) and all(item[public] == mine[public] for public in both)), None)
            if found is None:
                return False
            left.remove(found)
        return not left

    def take(self, form):
        """One form from the room, and what to answer. The answer is a status and codes, never a value."""
        with self.lock:
            if fault := form_fault(form, self.shape):
                return {"status": "again", "reason": fault}
            who = form["by"]
            if self.state != ("investigate" if who == INVESTIGATOR else "opinions") or who in self.forms:
                return {"status": "closed"}
            self.tries[who] = self.tries.get(who, 0) + 1
            try:
                return self.weigh(form, who)
            except (TypeError, KeyError, AttributeError, ValueError, IndexError) as exc:
                # Records or answers that don't look the way the maintainer's file says. Nobody guesses what they mean.
                self.emit("unreadable", by=who, error=f"{type(exc).__name__}: {exc}"[:300])
                return self.end("held", {topic: [*why, "unreadable"] for topic, why in self.open.items()})

    def weigh(self, form, who):
        fault = (self.misread if who in OPINIONS else self.unproven)(form)
        self.emit("form", by=who, form=canonical(form), attempt=self.tries[who], fault=fault)
        if fault and self.tries[who] < TRIES:
            return {"status": "again", **fault}
        self.forms[who] = None if fault else form
        if who == INVESTIGATOR:
            topics = self.request["topics"]
            if set(self.settled) == set(topics):
                return self.end("released", by=who)
            if set(self.settled) | set(self.waiting) == set(topics):
                self.draft = Release(self.run, self.request["order"], {topic: self.settled.get(topic) or self.waiting[topic] for topic in topics}, who)
            return self.end("held", self.open)
        return self.judge() if set(self.forms) == set(OPINIONS) else {"status": "taken"}

    def misread(self, form):
        """What is wrong with the rows in an opinion, or None. A session hears about a wrong row, and never about what a system says."""
        sources = self.sources()
        for topic, row in form["topics"].items():
            if any("system" in pointer for pointer in row["rows"].values()):
                return {"reason": "bad_pointer", "topic": topic}
            try:
                if row["conclusion"] not in UNRESOLVED:
                    self.fill(topic, row, self.pick(topic, row, sources))
            except Fault as fault:
                return {"reason": str(fault), "topic": topic}
        return None

    def unproven(self, form):
        """What keeps the investigator's result from going out, or None. It needs the same proof as anybody. If it leaves a topic open
        itself, that is a result as well, and a person answers. With a statement next to it, that one is proven for the draft."""
        if set(form["topics"]) != set(self.open):
            return {"reason": "wrong_topics"}
        sources, found, waiting = self.sources(), {}, {}
        for topic, row in form["topics"].items():
            try:
                if row["open"] and row["conclusion"] not in UNRESOLVED:
                    waiting[topic] = self.finished(topic, {**row, "open": False}, sources)
                elif row["open"] or row["conclusion"] in UNRESOLVED:
                    self.open[topic] = [*self.open[topic], "left_open"]
                else:
                    found[topic] = self.finished(topic, row, sources)
            except Fault as fault:
                return {"reason": str(fault), "topic": topic}
        self.settled.update(found)
        self.waiting.update(waiting)
        for topic in waiting:
            self.open[topic] = ["note"]
        return None

    def finished(self, topic, row, sources):
        """The release for one topic if this row settles it, with its proof read now."""
        if row["open"] or row["conclusion"] in UNRESOLVED:
            raise Fault("left_open")
        picked = self.pick(topic, row, sources)
        filled = self.fill(topic, row, picked)
        self.prove(row["conclusion"], picked, sources)
        self.rows[topic] = row
        return filled

    def moved(self):
        """Read the proof once more. A reply takes a minute to write, and a draft can wait for days. Meanwhile somebody can book, cancel or collect
        something. Returns what no longer holds, or None if everything released is still true."""
        sources, told_ = self.sources(), self.release or self.draft
        for topic, told in (told_.topics if told_ else {"": None}).items():
            try:
                if self.finished(topic, self.rows[topic], sources) != told:
                    return "changed"
            except Fault as fault:
                return str(fault)
            except (TypeError, KeyError, AttributeError, ValueError, IndexError, OSError):
                return "unreadable"
        return None

    def judge(self):
        """Both opinions are in. A topic is settled if they come to the same, nothing is open, and the proof is there."""
        sources, given = self.sources(), [self.forms[who] for who in OPINIONS]
        for topic in self.open:
            rows = [form and form["topics"][topic] for form in given]
            try:
                if None in rows:
                    raise Fault("no_valid_form")
                if any(row["open"] or row["conclusion"] in UNRESOLVED for row in rows):
                    raise Fault("left_open")
                if rows[0]["conclusion"] != rows[1]["conclusion"]:
                    raise Fault("disagree")
                one, other = (self.finished(topic, row, sources) for row in rows)
                if one != other:
                    raise Fault("disagree")
                self.settled[topic] = one
            except Fault as fault:
                self.open[topic] = [str(fault)]
        self.open = {topic: why for topic, why in self.open.items() if topic not in self.settled}
        if not self.open:
            return self.end("released", by="opinions")
        if not self.policy.systems:
            return self.end("held", self.open)
        self.state = "investigate"
        self.emit("judged", state=self.state, reasons=self.open)
        return {"status": "investigate", "topics": self.open}

    def end(self, state, reasons=None, by=""):
        self.state = state
        if state == "released":
            order = self.request["topics"]
            self.release = Release(self.run, self.request["order"], {topic: self.settled[topic] for topic in order}, by)
        self.emit("judged", state=state, reasons=reasons or {}, **({"by": by, "digest": self.release.digest} if self.release else {}))
        return {"status": state}

    def hold(self, reason):
        """The room ended without a result: it ran out of time, or its access was refused."""
        with self.lock:
            if self.state not in ("released", "held"):
                self.end("held", {topic: [*why, reason] for topic, why in self.open.items()})

    def serve(self, port=0, host="127.0.0.1"):
        """Listen for this ticket's forms. OpenShell lets the room reach nothing else that takes a body."""
        gate = self

        class Counter(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_POST(self):
                size = self.headers.get("Content-Length", "")
                try:
                    if self.path != "/form" or not size.isdigit() or not 0 < int(size) <= LARGEST:
                        raise ValueError
                    form = json.loads(self.rfile.read(int(size)))
                except ValueError:
                    self.close_connection = True
                    return self.say(400, {"status": "again", "reason": "not_a_form"})
                self.say(200, gate.take(form))

            def say(self, status, value):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.server = ThreadingHTTPServer((host, port), Counter)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        Thread(target=self.server.serve_forever, daemon=True).start()
        return self.port

    def close(self):
        """Take no more forms, whatever is still running in the room."""
        with self.lock:
            if self.state not in ("released", "held"):
                self.end("held", {topic: [*why, "room_closed"] for topic, why in self.open.items()})
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    @property
    def closed(self):
        return self.server is None and self.state in ("released", "held")


def askers(policy, order, records):
    """The accounts that this order's own row names. Only they get an automatic answer about it."""
    table, column = policy.requester["table"], policy.requester["column"]
    try:
        found = Sources(policy, order, str(date.min), records, None).values(f"{table}.{column}")
    except Fault:
        return set()
    return {str(name).lstrip("@").lower() for name in found}
