"""What the maintainer declares in replies.json, and the one form that may leave the records room.

The file says which statements a customer may hear, which cells of which table or system may fill their blanks, and what has to be
true at the source before a statement goes out. The room, the gate and OpenShell's middleware all check forms with this module."""

from copy import deepcopy
import json
import re

# Next to the maintainer's statements, the records can leave a matter open or have nothing on it. Then a person answers.
UNDECIDED, SILENT = "undecided", "not_on_record"
UNRESOLVED = {UNDECIDED, SILENT}
# Two sessions read the collected records. A third looks further when they can't settle it.
OPINIONS, INVESTIGATOR = ("first", "second"), "investigator"
BLANK = re.compile(r"\{(\w+)\}")


class Policy:
    """The parts of replies.json, checked. `facts` has every statement by name, with its topic in `about`."""

    def __init__(self, data):
        self.data = data
        self.order, self.not_public, self.while_checking = data["order"], data.get("not_public", ""), data.get("while_checking", "")
        self.requester, self.notes = data.get("requester"), list(data.get("notes", []))
        self.tables, self.systems = deepcopy(data.get("tables", {})), deepcopy(data.get("systems", {}))
        self.ids, self.topics, self.facts = data.get("ids", {}), {}, {}
        self.records_only = False
        for spec in self.sources().values():
            spec["public"] = {name: {"column": name, "form": form} if isinstance(form, str) else form for name, form in spec.get("public", {}).items()}
        for topic, entry in data["topics"].items():
            self.topics[topic] = {"question": entry["question"], "fields": entry.get("fields", {}), "facts": list(entry["facts"])}
            for name, fact in entry["facts"].items():
                if name in self.facts or name in UNRESOLVED or not re.fullmatch(r"\w+", name):
                    raise ValueError(f"Give each fact in replies.json a name of its own, without spaces: {name}.")
                self.facts[name] = {"rows": {}, "blanks": {}, "needs": [], **deepcopy(fact), "about": topic}

    def sources(self):
        """Every table and every resource of a system, by the name that replies.json uses for it."""
        return {**self.tables, **{f"{system}.{name}": spec for system, entry in self.systems.items() for name, spec in entry["resources"].items()}}

    def source(self, name):
        found = self.sources().get(name)
        if found is None:
            raise ValueError(f"replies.json names a source it doesn't describe: {name}.")
        return found

    def said(self, name, order, values, part="when"):
        """The maintainer's sentence with its blanks filled in."""
        return BLANK.sub(lambda blank: str({"order": order, **values}.get(blank[1], blank[0])), self.facts[name].get(part, ""))


def load(source):
    """Read replies.json. A ValueError tells the maintainer in a sentence what to correct."""
    try:
        policy = Policy(json.loads(source) if isinstance(source, str) else source)
        check(policy)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"replies.json is missing something or has it in the wrong place: {exc}") from None
    except re.error as exc:
        raise ValueError(f"`{exc.pattern}` in replies.json is not a pattern Python can read: {exc}") from None
    return policy


def check(policy):
    re.compile(policy.order)
    for name, spec in policy.sources().items():
        for shown, how in spec["public"].items():
            # A customer may see an ID, a date, a time or a status. Free text could say anything.
            if re.fullmatch(how["form"], "any words at all"):
                raise ValueError(f"The pattern for {shown} in {name} lets whole sentences through. Notes are never shown to a customer.")
        joined(policy, name)
        states = spec.get("states")
        if states and set(states["live"]) & set(states["ended"]):
            raise ValueError(f"A state of {name} is both live and ended.")
        if spec.get("copy_of"):
            policy.source(spec["copy_of"])
        for variable in BLANK.findall(spec.get("path", "")):
            form(policy, spec, variable)
    for name, fact in policy.facts.items():
        problem = trouble(policy, name, fact)
        if problem:
            raise ValueError(f"Look at {name} in replies.json. {problem}")
    for topic, entry in policy.topics.items():
        shown = {public for name in entry["facts"] for sources in policy.facts[name]["rows"].values() for one in sources
                 for public in policy.source(one)["public"]}
        if missing := set(entry["fields"]) - shown:
            raise ValueError(f"No row that {topic} uses has a public {', '.join(sorted(missing))}.")


def joined(policy, name, seen=()):
    """Follow how a source belongs to an order. It has to end at a column with the order number."""
    if name in seen:
        raise ValueError(f"{name} belongs to an order only through itself.")
    # A calendar or a price list belongs to nobody. It can prove something, but its rows are never shown to a customer.
    owner = None if policy.source(name).get("shared") else policy.source(name)["order"]
    for link in owner.values() if isinstance(owner, dict) else ():
        joined(policy, link.partition(".")[0], (*seen, name))


def trouble(policy, name, fact):
    """What is wrong with one statement, or None."""
    if not all(isinstance(fact.get(part), str) and fact[part].isprintable() and 4 <= len(fact[part]) <= 400 for part in ("when", "next")):
        return "It needs `when` and `next`, each a sentence or two."
    if loose := set(BLANK.findall(fact["when"] + fact["next"])) - {"order", *fact["blanks"]}:
        return "Say in `blanks` where this comes from: " + ", ".join(sorted(loose)) + "."
    for blank, where in fact["blanks"].items():
        role, _, public = where.partition(".")
        if role not in fact["rows"] or any(public not in policy.source(one)["public"] for one in fact["rows"][role]):
            return f"{blank} needs a row in `rows`, and {public or 'its column'} has to be public in each source of that row."
    if shared := [one for sources in fact["rows"].values() for one in sources if policy.source(one).get("shared")]:
        return f"{shared[0]} belongs to no order, so its rows can't fill a blank."
    if not fact["needs"]:
        return "Say in `needs` what has to be true, and where, before this may go out."
    return next(filter(None, (loose_end(policy, fact, need) for need in fact["needs"])), None)


def loose_end(policy, fact, need):
    """What is wrong with one thing that has to be true, or None."""
    if "any" in need:
        return next(filter(None, (loose_end(policy, fact, option) for option in need["any"])), None)
    if "earlier" in need:
        return None if {cell.partition(".")[0] for cell in need["earlier"]} <= set(fact["rows"]) else "`earlier` compares two of its `rows`."
    spec = policy.source(need["in"])
    if spec.get("copy_of"):
        return f"{need['in']} is only a copy, so it can't prove how things stand now. Use {spec['copy_of']}."
    if len({"live", "has", "lacks", "covers"} & set(need)) != 1:
        return "Each need has one of `live`, `has`, `lacks` or `covers`."
    if "covers" in need:
        policy.source(need["covers"]["in"])
    if "live" in need and not spec.get("states"):
        return f"Say in `states` of {need['in']} which values are live and which are ended."
    if set(need.get("is", ())) - set(fact["rows"]):
        return "`is` names a row that isn't in `rows`."
    return None


def form(policy, spec, variable):
    """What a part of a path looks like, such as PU-[0-9]+ for {pickup_id}."""
    if variable == "order":
        return policy.order
    for found in (spec, *policy.sources().values()):
        if variable in found["public"]:
            return found["public"][variable]["form"]
    if variable not in policy.ids:
        raise ValueError(f"Say in `ids` what a {variable} looks like.")
    return policy.ids[variable]


def pattern(policy, spec, order):
    """The paths of a resource that this ticket may use: its own order number, and IDs only in the shape they have."""
    parts = re.split(r"(\{\w+\})", spec["path"])
    return "".join((re.escape(order) if part == "{order}" else f"(?:{form(policy, spec, part[1:-1])})") if BLANK.fullmatch(part) else re.escape(part)
                   for part in parts)


def files(policy):
    """Every file of the records that the room may read."""
    return list(dict.fromkeys([*(spec["file"] for spec in policy.tables.values()), *policy.notes]))


def addresses(pages, system):
    """Every address of one system that this ticket may use, written out. `pages` has them by resource, see resolver.py."""
    return sorted({path for name, paths in pages.items() if name.partition(".")[0] == system for path in paths})


def reads(policy, order, pages=None):
    """What the room may ask each system for, as full-match patterns for the middleware. With `pages` there is no free part left in them."""
    if pages is not None:
        return {system: [re.escape(path) for path in addresses(pages, system)] for system in policy.systems}
    return {system: list(dict.fromkeys(pattern(policy, spec, order) for spec in entry["resources"].values())) for system, entry in policy.systems.items()}


def rules(policy, order):
    """The same as OpenShell writes it in a network rule, where * is one part of a path."""
    return {system: list(dict.fromkeys(BLANK.sub(lambda part: order if part[1] == "order" else "*", spec["path"]) for spec in entry["resources"].values()))
            for system, entry in policy.systems.items()}


def schema(policy, topics, order, pages=None):
    """What a form may say about this ticket. It comes from the maintainer's file and the public issue. With `pages` a form can only point to an
    address that is written out there. The gate looks there with its own key, so a free part would be a way out as well."""
    def shape(one):
        return pattern(policy, policy.source(one), order) if pages is None else "|".join(map(re.escape, pages[one])) or "(?!)"

    def allowed(sources):
        return {"tables": [one for one in sources if one in policy.tables],
                "resources": {one: {"path": shape(one), "list": bool(policy.source(one).get("list"))}
                              for one in sources if one not in policy.tables}}
    return {"topics": {topic: {**{name: {role: allowed(sources) for role, sources in policy.facts[name]["rows"].items()}
                                  for name in policy.topics[topic]["facts"]}, **{name: {} for name in sorted(UNRESOLVED)}} for topic in topics}}


def form_fault(form, schema):
    """Why this is not a form, as a short code, or None. A form has no place for words or values of its own."""
    if not isinstance(form, dict) or set(form) != {"by", "topics"} or form["by"] not in (*OPINIONS, INVESTIGATOR) or not isinstance(form["topics"], dict):
        return "not_a_form"
    asked, given = set(schema["topics"]), set(form["topics"])
    # The investigator only gets the topics that are still open.
    if not given or given - asked or form["by"] in OPINIONS and given != asked:
        return "wrong_topics"
    for topic, row in form["topics"].items():
        if not isinstance(row, dict) or set(row) != {"conclusion", "open", "rows"} or not isinstance(row["open"], bool) or not isinstance(row["rows"], dict):
            return "not_a_form"
        if not isinstance(row["conclusion"], str) or row["conclusion"] not in schema["topics"][topic]:
            return "unknown_conclusion"
        roles = schema["topics"][topic][row["conclusion"]]
        if set(row["rows"]) != set(roles):
            return "wrong_rows"
        if not all(points(pointer, roles[role]) for role, pointer in row["rows"].items()):
            return "bad_pointer"
    return None


def points(pointer, allowed):
    """True for a pointer to a line of an allowed table or to an allowed resource."""
    def count(value):
        return type(value) is int and 0 < value < 100000
    if not isinstance(pointer, dict):
        return False
    if set(pointer) == {"table", "line"}:
        return isinstance(pointer["table"], str) and pointer["table"] in allowed["tables"] and count(pointer["line"])
    if set(pointer) - {"item"} != {"system", "path"} or not all(isinstance(pointer[part], str) and len(pointer[part]) <= 120 for part in ("system", "path")):
        return False
    return any(name.partition(".")[0] == pointer["system"] and re.fullmatch(how["path"], pointer["path"])
               and ("item" in pointer) == how["list"] and count(pointer.get("item", 1)) for name, how in allowed["resources"].items())


def canonical(form):
    """The one way to write a form down, so that spacing, order or escapes carry nothing."""
    return json.dumps(form, sort_keys=True, separators=(",", ":"))


def without_systems(policy):
    """The same policy for an office that has only its own records. What a system would prove falls to the table that copies it."""
    data = deepcopy(policy.data)
    copies = {(spec["copy_of"].partition(".")[0], spec.get("thing")): name for name, spec in policy.tables.items() if spec.get("copy_of") and spec.get("states")}

    def local(need):
        """The need on the office's own copy, or None if it keeps none of this."""
        if "in" not in need or need["in"] in policy.tables:
            return need
        table = copies.get((need["in"].partition(".")[0], policy.source(need["in"]).get("thing")))
        return {**need, "in": table} if table else None
    for spec in data["tables"].values():
        spec.pop("copy_of", None)
    data["systems"] = {}
    for entry in data["topics"].values():
        for fact in entry["facts"].values():
            fact["rows"] = {role: [one for one in sources if one in data["tables"]] for role, sources in fact.get("rows", {}).items()}
            needs = [need for need in map(local, fact["needs"]) if need]
            fact["needs"] = [need for n, need in enumerate(needs) if need not in needs[:n]]
    # This is not checked again: with the systems gone, some statements have less proof than the maintainer asked for.
    bare = Policy(data)
    bare.records_only = True
    return bare
