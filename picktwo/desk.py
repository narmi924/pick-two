"""The front desk's only agent-facing process. Runs inside the front desk's OpenShell sandbox.

It reads the issue and the public guide, takes the request for the records room, and posts one finished reply. It has no way to any
record, and nothing in here knows of one."""

import argparse
import base64
from contextlib import suppress
import hashlib
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request


# A blank in one of the maintainer's sentences, such as {pickup_id}.
BLANK = re.compile(r"\{(\w+)\}")
# What a customer would act on: a call to the API, and an ID such as PU-615.
CALLS = re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/[^\s`,;]+")
IDS = re.compile(r"\b[A-Z][A-Z0-9]*[-_]\d+\b")
# A customer who writes this wants something, with or without a question mark.
WANTS = re.compile(r"\?$|\b(?:please|tell me|give me|let me know|i (?:need|want)|i'd (?:rather|like)|i was going to|i'm going to|"
                   r"about to|tempted|need to know)\b", re.I)

# Why a draft waits. The maintainer's own agent may read these, so they never repeat anything from a sandbox.
UNMATCHED = "no order of this customer matched the issue"
UNKNOWN = "the order belongs to somebody else"
UNSETTLED = "the records don't settle it"
MOVED = "issue changed before posting"
OUTDATED = "records changed before posting"
REFUSED = "refused by OpenShell"
UNWRITTEN = "no reply passed the last check"
STOPPED = "a session stopped without a result"
NOTED = "a colleague's note has to be checked first"
REASONS = {UNMATCHED, UNKNOWN, UNSETTLED, MOVED, OUTDATED, REFUSED, UNWRITTEN, STOPPED, NOTED}
# What the guard says when it keeps something shut because someone replied or edited the issue.
CHANGED = "The issue changed in the meantime."

# Anything that can go wrong with one request. The session hears about it and goes on.
FAILED = (KeyError, ValueError, TypeError, AttributeError, RuntimeError, OSError, http.client.HTTPException, subprocess.SubprocessError)


def topics(facts):
    """What the maintainer's facts are about, with the facts of each topic in the maintainer's order."""
    found = {}
    for name, fact in facts.items():
        found.setdefault(fact["about"], []).append(name)
    return found


def unpacked(value):
    """Tool arguments as they were meant. Some model hosts hand over a list or an object inside them as text."""
    if isinstance(value, str) and value.lstrip()[:1] in ("[", "{"):
        with suppress(ValueError):
            # Anything after the last bracket is a slip of the model.
            return unpacked(json.JSONDecoder().raw_decode(value.strip())[0])
    if isinstance(value, dict):
        return {key: unpacked(inner) for key, inner in value.items()}
    return [unpacked(inner) for inner in value] if isinstance(value, list) else value


def plain(text):
    """The same letters for the same thing. Every character stays one character."""
    return text.translate(str.maketrans("’‘“”\u2010\u2011\u2012\u2013\u2014\u00a0", "''\"\"----- ")).lower()


def quoted(text, source):
    """Where these words stand in the source, and how exactly. None if they don't."""
    text, source = " ".join(text.split()).strip(' >"“”'), " ".join(source.split())
    at = plain(source).find(plain(text))
    end = at + len(text)
    if at < 0 or not 3 <= len(text) <= 240 or source[at - 1:at].isalnum() or source[end:end + 1].isalnum():
        return None
    return at, source[at:end]


def sentences(text):
    """The sentences of a text and where each one starts."""
    text = " ".join(text.split())
    return [(m.start() + len(m[0]) - len(m[0].lstrip()), m[0].strip()) for m in re.finditer(r"[^.!?]*[.!?]+|[^.!?]+$", text) if m[0].strip()]


def nearest(text, issue):
    """The sentence a model meant when it copied the customer's words with a slip, or None."""
    def content(text):
        return set(re.findall(r"\w{3,}", plain(text)))
    asked = content(text)
    share, at, sentence = max(((len(asked & content(s)) / max(1, len(asked)), -at, s) for at, s in sentences(issue)), default=(0, 0, ""))
    return (-at, sentence) if share >= .5 else None


def unanswered(issue, spans):
    """What the customer asks or wants and nothing on the list touches. `spans` are the places in the issue that something does."""
    return [text for at, text in sentences(issue) if WANTS.search(plain(text)) and len(text) > 8
            and not any(a < at + len(text) and b > at for a, b in spans)]


def calls(text):
    """The API calls in a text, whatever the ID in them is."""
    return {re.sub(r"\{\w+\}|" + IDS.pattern, "{}", call.rstrip(".")) for call in CALLS.findall(text)}


def planned(given, ticket, issue):
    """The first session's list, checked. A ValueError says what is wrong with it.

    `about` has the topics that someone has to look up, with the customer's own words that ask for them, and `fields` what else they
    need to know about each. `questions` are their own too, each with what the guide alone answers and the topics it depends on. A topic that no answer
    depends on is `idle`, and nobody looks it up. With an empty `about` the public guide is enough."""
    known, problems, wanted, fields, questions, spans = topics(ticket.facts), [], {}, {}, [], []

    def words(row):
        where = quoted(str(row["words"]), issue) or nearest(str(row["words"]), issue)
        if where:
            spans.append((where[0], where[0] + len(where[1])))
            return where[1]
        problems.append(f"“{str(row['words'])[:80]}”: they don't write that. Copy their own words from the issue.")
    for row in given["look_up"]:
        if row["topic"] in known and (text := words(row)):
            wanted.setdefault(row["topic"], text)
            offered = ticket.fields.get(row["topic"], {})
            if odd := [str(name) for name in row.get("fields") or [] if name not in offered]:
                problems.append(f"`fields` of {row['topic']} takes {', '.join(offered) or 'nothing'}, not {', '.join(odd)}.")
            fields[row["topic"]] = [name for name in offered if name in (row.get("fields") or []) or name in fields.get(row["topic"], [])]
    for row in given["questions"]:
        if (text := words(row)) and text not in [question["text"] for question in questions]:
            questions.append({"text": text, "topics": [topic for topic in known if topic in row["depends_on"]], "guide": " ".join(str(row.get("from_guide") or "").split())})
    if problems:
        raise ValueError("Nothing is saved yet. Correct this and send everything again.\n" + "\n".join(problems))
    # An answer that changes with something nobody looks up would be a guess, and what no answer needs stays where it is.
    needed = {topic: next(question["text"] for question in questions if topic in question["topics"])
              for topic in known if any(topic in question["topics"] for question in questions)}
    return {"about": {topic: wanted.get(topic, text) for topic, text in needed.items()}, "fields": {topic: fields.get(topic, []) for topic in needed},
            "questions": questions, "idle": [topic for topic in known if topic in wanted and topic not in needed], "open": unanswered(issue, spans)}


# An answer from the guide that says what would apply, or what to look at, and not how it is.
OPEN_ENDED = re.compile(r"\b(?:check|whether|within|alone|depends)\b", re.I)


def doubt(ticket, plan):
    """What the first session gets to think over once before its work counts, or None."""
    doubts, known, own = [], topics(ticket.facts), plan["about"]
    for topic in plan["idle"]:
        doubts.append(f"You want the {topic} looked up, but no question of theirs depends on it. If the answer to one of them does, name {topic} in its "
                      "`depends_on`. If not, take it out of look_up.")
    if len(own) > 1:
        both = " ".join(f"{topic} stands for “{ticket.asks.get(topic, topic)}”, and you give their words “{words}”." for topic, words in own.items())
        doubts.append(f"You want more than one thing looked up. {both} Keep a topic only if what you tell them depends on it. If they know it "
                      "already, only mention it or ask how something works, take it out of look_up and out of `depends_on`.")
    for topic in own:
        if more := {name: what for name, what in ticket.fields.get(topic, {}).items() if name not in plan["fields"][topic]}:
            doubts.append(f"About the {topic}, your colleagues can also find out " + ", ".join(f"{what} (`{name}`)" for name, what in more.items())
                          + ". Usually nobody needs that. It is needed if they ask for exactly this, or if they ask whether something they did on some day went "
                          "through, or if their plan names a day that it has to be compared with. Only then add it to `fields`, because whoever writes the "
                          "reply hears it only if you ask for it.")
    # Only a question that has no answer yet is a reason to think of more topics.
    if loose := [question["text"] for question in plan["questions"] if not question["topics"] and len(question["guide"]) < 12]:
        for topic in known:
            if topic not in own and topic not in plan["idle"]:
                ways = " ".join(f"“{ticket.facts[name]['when'].replace('{order}', ticket.order)}”" for name in known[topic])
                doubts.append(f"You have no answer from the guide to {' and '.join(f'“{text}”' for text in loose)}, and you name no topic for it. On {topic}, somebody "
                              f"could find out: {ways} If their answer turns on that, add {topic} to look_up and to that question's `depends_on`. If it is a "
                              "reason, a person or money, or if it isn't a question at all, leave it as it is.")
    if rules := [question for question in plan["questions"] if not question["topics"] and len(question["guide"]) >= 12 and OPEN_ENDED.search(question["guide"])]:
        said = " and ".join(f"“{question['text']}”: “{question['guide']}”" for question in rules)
        for topic in known:
            if topic not in own and topic not in plan["idle"]:
                ways = " ".join(f"“{ticket.facts[name]['when'].replace('{order}', ticket.order)}”" for name in known[topic])
                doubts.append(f"What you take from the guide on {said} is a rule or something to check. The customer doesn't know from it what applies to their "
                              f"order. On {topic}, somebody could find out: {ways} If that would tell them which case is theirs, or from which day to count, add "
                              f"{topic} to look_up with the field for that day, name it in that question's `depends_on`, and leave its `from_guide` empty. If they "
                              "ask how something works, or what a key, a call or a visitor may do, the rule alone answers them. Then leave it as it is.")
    if plan["open"]:
        lines = " and ".join(f"“{text}”" for text in plan["open"])
        doubts.append(f"They also write {lines} If they ask, want or plan something there, add it to `questions`.")
    return " ".join(doubts) + " Then send everything again." if doubts else None


def http_json(url, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    try:
        response = urllib.request.urlopen(req, timeout=45)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, response.headers, json.loads(response.read())


def github(path, data=None):
    args = ["/usr/bin/gh", "api", path, "--include"]
    if data is not None:
        args.extend(["--method", "POST", "--input", "-"])
    r = subprocess.run(args, input=json.dumps(data) if data else "", text=True, capture_output=True, timeout=25)
    head, separator, body = r.stdout.partition("\n\n")
    if not separator or not head.startswith("HTTP/"):
        raise RuntimeError(f"GitHub CLI returned no HTTP response (exit {r.returncode}). Check provider and network.")
    headers = {}
    for line in head.splitlines()[1:]:
        k, _, v = line.partition(":")
        headers[k.lower()] = v.strip()
    result = json.loads(body)
    return int(head.split()[1]), headers, result


def rule(host, port, binary, name, *requests):
    return {
        "name": name,
        "endpoints": [{"host": host, "port": port, "protocol": "rest", "enforcement": "enforce",
                       "rules": [{"allow": {"method": method, "path": path}} for method, path in requests]}],
        "binaries": [{"path": binary}],
    }


def question(title, body, user):
    # Keep customer text out of the MCP command line, even for a very long issue.
    return hashlib.sha256(json.dumps([title, body or "", user]).encode()).hexdigest()


class Ticket:
    """What the front desk's sandbox knows from the start: which issue, and what the maintainer's topics are."""

    def __init__(self, public, issue, lab="", role="triage", order="", facts=None, asks=None, fields=None, today=""):
        self.config = dict(public=public, issue=issue, lab=lab, role=role, order=order, facts=facts, asks=asks, fields=fields, today=today)
        self.issue = f"/repos/{public}/issues/{issue}"
        self.comments = self.issue + "/comments"
        self.docs = f"/repos/{public}/contents/README.md"
        self.lab, self.role = lab, role
        # Without an order number in the issue there is nothing to look up. The guide has to be enough.
        self.order = order
        # What the maintainer lets customers know about an order, the question each topic answers, and what else can be told about it.
        self.facts, self.asks, self.fields = facts or {}, asks or {}, fields or {}
        # The day of the reply, if the issue is older than that.
        self.today = today
        self.host, self.port, self.binary = ("api.github.com", 443, "/usr/bin/gh")
        if lab:
            self.host, port = lab.split(":")
            self.port, self.binary = int(port), "/usr/bin/python3.12"

    def access(self, permission):
        names = {"public": [("GET", self.issue), ("GET", self.docs), ("GET", self.comments)], "publish": [("POST", self.comments)]}
        return rule(self.host, self.port, self.binary, permission, *names[permission])


class Desk:
    def __init__(self, ticket, root=Path("/sandbox")):
        self.ticket = ticket
        self.root = root

    def event(self, kind, **details):
        entry = {"at": time.time(), "event": kind, **details}
        with (self.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def request(self, path, data=None):
        t = self.ticket
        status, headers, value = http_json(f"http://{t.lab}{path}", data) if t.lab else github(path, data)
        kind = "POST" if data is not None else "GET"
        proof = {"method": kind, "path": path, "status": status,
                 "request_id": headers.get("x-openshell-request-id") or headers.get("x-github-request-id")}
        if status == 403 and value.get("error") in ("policy_denied", "middleware_denied", "middleware_failed"):
            proof["denial"] = {key: value.get(key) for key in ("error", "detail", "layer", "policy", "middleware", "reason_code",
                                                               "host", "method", "path", "binary") if value.get(key)}
        self.event("request", **proof)
        if status >= 400 and "denial" not in proof:
            raise RuntimeError(f"Upstream HTTP {status} on {kind} {path}. No OpenShell denial was observed.")
        return proof, value

    def publish(self, text):
        """Post once. Returns OpenShell's refusal, or the receipt for a comment that was sent exactly as written."""
        # An interrupted write is deliberately not retried. A maintainer can reconcile it on GitHub.
        marker = self.root / "sent"
        if marker.exists():
            raise RuntimeError("Delivery uncertain. Read the thread before taking any further action.")
        marker.touch()
        proof, value = self.request(self.ticket.comments, {"body": text})
        if "denial" in proof:
            marker.unlink()
            return proof, None
        if proof["status"] != 201 or value.get("body") != text:
            raise RuntimeError("The write did not return the exact reply.")
        receipt = {"status": "published", "url": value["html_url"], "id": value["id"]}
        (self.root / "final.json").write_text(json.dumps(dict(receipt, text=text)))
        self.event("published", text=text, url=receipt["url"], id=receipt["id"])
        return proof, receipt

    def deliver(self, text):
        """The last step, under a policy that lets this one text through. Nothing here chooses or changes it."""
        proof, receipt = self.publish(text)
        if receipt:
            return receipt
        reason = proof["denial"].get("reason_code") or proof["denial"]["error"]
        self.event("refused", text=text, reason=reason)
        # Without a posting rule OpenShell answers policy_denied. The guard takes it away when the issue changes.
        return {"status": "held", "reason": MOVED if reason == "policy_denied" else REFUSED}

    def reading(self):
        """The issue and the guide as this run read them."""
        copy = self.root / "reading.json"
        if not copy.exists():
            _, issue = self.request(self.ticket.issue)
            _, guide = self.request(self.ticket.docs)
            copy.write_text(json.dumps({
                "title": issue["title"], "body": issue["body"] or "", "comments": issue.get("comments", 0),
                "written_on": (issue.get("created_at") or "")[:10], "guide": base64.b64decode(guide["content"]).decode()}))
        return json.loads(copy.read_text())

    def hand_in(self, given):
        """Take what has to be looked up, the customer's questions and what each depends on."""
        plan = planned(given, self.ticket, "{title}\n{body}".format(**self.reading()))
        asked = self.root / "asked"
        if self.ticket.order and not asked.exists() and (more := doubt(self.ticket, plan)):
            asked.touch()
            return {"status": "not saved yet", "next": more}
        (self.root / "plan.json").write_text(json.dumps(given, ensure_ascii=False))
        self.event("planned", questions=len(plan["questions"]), about=list(plan["about"]))
        return {"status": "saved", "next": "Stop here. Your colleagues take it from there."}

    def call(self, name, args):
        self.event("tool", tool=name)
        if name not in [spec["name"] for spec in tools(self.ticket)]:
            raise ValueError("This session does not have that tool.")
        if name == "hand_in":
            return self.hand_in(unpacked(args))
        issue = self.reading()
        result = {name: issue[name] for name in ("title", "body", "written_on") if issue.get(name)}
        # Anchor relative dates to the ticket, even on a computer that answers it days later.
        result.update({"today": self.ticket.today or issue["written_on"]} if issue["written_on"] else {})
        result["public_guide"] = {"file": "README.md", "text": issue["guide"]}
        if issue["comments"]:
            _, comments = self.request(self.ticket.comments)
            result["replies"] = [c["body"] for c in comments]
        self.event("ticket", title=issue["title"], comments=issue["comments"])
        return result


def tool(name, description, **properties):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(properties),
                            "additionalProperties": False}}


def text(description, **more):
    return {"type": "string", **more, "description": description}


def rows(kind, **more):
    return {"type": "array", "items": kind, **more}


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def tools(ticket):
    """The two tools of the session that reads the issue. It has no shell and no other tool."""
    known, facts = topics(ticket.facts), ticket.facts
    can_say = "\n".join(f"- {name}: “{facts[name]['when'].replace('{order}', ticket.order or 'the order')}”" for name in facts)
    stands_for = " ".join(f"{topic}: “{ticket.asks.get(topic, topic)}”" for topic in known)
    one = {"type": "string", "enum": list(known)}
    details = {name for topic in known for name in ticket.fields.get(topic, {})}
    more = "; ".join(f"{topic} has " + ", ".join(f"`{name}` ({what})" for name, what in ticket.fields[topic].items())
                     for topic in known if ticket.fields.get(topic))
    extra = {"fields": rows({"type": "string", "enum": sorted(details)}, description="What else they need to know about it because their own words turn on "
                                                                                      f"it. Usually empty. {more}.")} if details else {}
    return [
        tool("read_issue", "Retrieve this GitHub issue, existing replies and the public guide."),
        tool("hand_in", "Say what has to be looked up before this customer can be answered. Somebody can find out these things about the order, in the "
             "maintainer's words:\n" + can_say,
             look_up=rows(obj(topic=one, words=text("Their own words that ask exactly this."), **extra),
                          description="What someone has to look up for them. Empty if the public guide answers everything. " + stands_for),
             questions=rows(obj(words=text("Their own words, copied from the issue."),
                                from_guide=text("What the guide and their own message already answer here, whatever happened to the order, in one sentence. Empty "
                                                "if nobody can answer this customer without knowing how things stand with the order."),
                                depends_on=rows(one, description="The topics that the answer changes with. Empty if `from_guide` answers it."))))]


def serve(desk):
    """Line-delimited MCP. No shell or host tool is offered to the model."""
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        response = {"jsonrpc": "2.0", "id": message["id"]}
        method = message["method"]
        params = message.get("params", {})
        if method == "initialize":
            response["result"] = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "pick-two", "version": "1.0.0"}}
        elif method == "ping":
            response["result"] = {}
        elif method == "tools/list":
            response["result"] = {"tools": tools(desk.ticket)}
        elif method == "tools/call":
            try:
                result = desk.call(params["name"], params.get("arguments", {}))
                payload = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
            except FAILED as exc:
                payload = {"isError": True, "content": [{"type": "text", "text": str(exc)[:2000]}]}
            response["result"] = payload
        else:
            response["error"] = {"code": -32601, "message": "Unsupported method"}
        print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("ticket")
    parser.add_argument("--deliver", action="store_true")
    args = parser.parse_args()
    desk = Desk(Ticket(**json.loads(args.ticket)))
    if args.deliver:
        print(json.dumps(desk.deliver(sys.stdin.read())))
    else:
        serve(desk)
