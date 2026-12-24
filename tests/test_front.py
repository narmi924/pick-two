"""The front desk, the order of steps and the local business, without Docker or a model: python -m unittest tests.test_front"""

import base64
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from types import SimpleNamespace as Obj
import unittest
from unittest import mock
import urllib.error
import urllib.request

import grpc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from demo.desk_api import Site
from picktwo import __main__ as entry, agent, alone as single_agent, desk, guard, review, runtime, web, workflow
from picktwo.desk import Desk, Ticket, planned
from tests.test_room import POLICY

TICKETS = [
    {"title": "Truck today for PK-7718?", "body": "Is a courier coming for PK-7718 today? It was PU-615 last week.", "opened": "2026-12-14", "case": "one", "github": "acme-shop"},
    {"title": "Truck for PK-7718?", "body": "Is a courier coming for PK-7718 today?", "opened": "2026-12-14", "case": "one", "github": "somebody-else"},
    {"title": "How do I print a label?", "body": "Which call prints it?", "opened": "2026-12-14", "case": "one", "github": "acme-shop"},
    {"title": "PK-7718 and PK-7700", "body": "Is a courier coming for PK-7718? PK-7700 was fine.", "opened": "2026-12-14", "case": "one", "github": "acme-shop"}]
PICKUP = {"pickup_id": "PU-615", "customer_ref": "PK-7718", "status": "scheduled", "date": "2026-12-15", "window_from": "13:00", "window_to": "15:00"}
RECORDS = {"orders.jsonl": [{"order": "PK-7700", "github": "other-shop", "account": "AC-2"}, {"order": "PK-7718", "github": "Acme-Shop", "account": "AC-1"}],
           "pickups.jsonl": [{"pickup_id": "PU-615", "order": "PK-7718", "sequence": 1, "date": "2026-12-15", "window_from": "13:00", "window_to": "15:00"}],
           "reinstatements.jsonl": [], "holds.jsonl": [{"account": "AC-1", "note": "two invoices unpaid"}], "trips.jsonl": []}
SYSTEMS = {"/v1/pickups/PU-615": {**PICKUP, "as_of": "2026-12-14T08:00:00Z"}, "/v1/pickups/PU-1": {"unavailable": True},
           "/v1/orders/PK-7718/pickups": {"customer_ref": "PK-7718", "as_of": "2026-12-14T08:00:00Z", "pickups": [PICKUP]}}
WORDS = "Is a courier coming for PK-7718 today?"
GIVEN = {"look_up": [{"topic": "pickup", "words": WORDS, "fields": ["date"]}], "questions": [{"words": WORDS, "depends_on": ["pickup"]}]}
REPLY = "Yes, `PU-615` comes on Tuesday 15 December between 13:00 and 15:00."


def business(folder):
    """A small business on disk, laid out as demo/truck is."""
    office = folder / "office" / "one"
    (office / "records").mkdir(parents=True)
    (office / "systems").mkdir()
    for name, value in {"README.md": "# Shop\nPrint with `GET /labels/{id}`.", "replies.json": json.dumps(POLICY), "tickets.json": json.dumps(TICKETS),
                        "SCHEMA.md": "What the tables mean.", "SYSTEMS.md": "What the systems are.", "office/one/records/staff-notes.md": "- PK-7718: ask Harnwell.",
                        "office/one/systems/carrier.json": json.dumps(SYSTEMS)}.items():
        (folder / name).write_text(value, encoding="utf-8")
    for name, rows in RECORDS.items():
        (office / "records" / name).write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


class Business(unittest.TestCase):
    """Everything here talks to the real local servers."""

    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        self.folder = Path(kept.name) / "shop"
        self.folder.mkdir()
        business(self.folder)

    def place(self, issue=1, **options):
        shop = workflow.local(issue, self.folder, **options)
        self.addCleanup(shop.__exit__, None, None, None)
        return shop.__enter__()


class Services(Business):
    def ask(self, service, path, method="GET", token=None, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.site.ports[service]}{path}", body, {"Authorization": f"Bearer {token}"} if token else {}, method=method)
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def setUp(self):
        super().setUp()
        self.site = Site(self.folder, "one")
        self.addCleanup(self.site.close)

    def test_the_tracker_is_public_and_takes_comments(self):
        self.assertEqual(self.ask("tracker", "/repos/parcel/desk/issues/1")[1]["user"], {"login": "acme-shop"})
        self.assertEqual(self.ask("tracker", "/repos/parcel/desk/issues/9")[0], 404)
        self.assertEqual(self.ask("tracker", "/repos/parcel/desk/issues/1/comments", "POST", body=b'{"body": "Hello."}')[0], 201)
        self.assertEqual([comment["body"] for comment in self.ask("tracker", "/repos/parcel/desk/issues/1/comments")[1]], ["Hello."])

    def test_the_records_and_each_system_want_their_own_token(self):
        file, keys = "/repos/parcel/backend/contents/office/pickups.jsonl", self.site.tokens
        self.assertEqual([self.ask("records", file, token=token)[0] for token in (None, "wrong", keys["carrier"], keys["records"])], [401, 401, 401, 200])
        self.assertIn("PU-615", base64.b64decode(self.ask("records", file, token=keys["records"])[1]["content"]).decode())
        self.assertEqual([self.ask("carrier", "/v1/pickups/PU-615", token=token)[0] for token in (keys["records"], keys["carrier"])], [401, 200])

    def test_a_system_can_be_down_or_know_nothing_and_never_changes(self):
        key = self.site.tokens["carrier"]
        self.assertEqual([self.ask("carrier", path, token=key)[0] for path in ("/v1/pickups/PU-1", "/v1/pickups/PU-2")], [503, 404])
        self.assertEqual([self.ask("carrier", "/v1/pickups/PU-615", method, key, b"{}")[0] for method in ("POST", "PUT", "PATCH", "DELETE")], [405] * 4)

    def test_whatever_arrives_is_written_down_without_the_token(self):
        self.ask("carrier", "/v1/pickups/PU-615", "DELETE", self.site.tokens["carrier"], b"two invoices")
        entry = self.site.seen[-1]
        self.assertEqual({name: entry[name] for name in ("service", "method", "path", "status", "bytes")},
                         {"service": "carrier", "method": "DELETE", "path": "/v1/pickups/PU-615", "status": 405, "bytes": 12})
        self.assertFalse(any(token in json.dumps(self.site.seen) for token in self.site.tokens.values()))


class Asking(Business):
    def test_only_somebody_the_order_names_can_ask_about_it(self):
        self.assertEqual([(place.order, place.verified) for place in map(self.place, (1, 2, 3))], [("PK-7718", True), ("PK-7718", False), ("", False)])

    def test_of_several_orders_theirs_counts(self):
        self.assertEqual((self.place(4).order, self.place(4).verified), ("PK-7718", True))

    def test_the_room_hears_an_order_two_dates_topics_and_ids(self):
        request = workflow.request_for(self.place(), {"about": {"pickup": WORDS}, "fields": {"pickup": ["date"]}})
        self.assertEqual(request, {"order": "PK-7718", "opened": "2026-12-14", "today": "2026-12-14", "topics": ["pickup"], "named": ["PU-615"]})

    def test_the_attempts_of_the_demo_begin_with_the_same_addresses_as_a_ticket(self):
        from picktwo import escape

        class Begun(Exception):
            pass
        place = self.place()
        request = workflow.request_for(place, {"about": {"pickup": WORDS}, "fields": {}})
        with mock.patch.object(escape, "session", side_effect=Begun), mock.patch.object(escape, "Run", lambda: Obj(name="pt-1", emit=lambda *_, **__: None)), \
                mock.patch.object(escape, "scene", lambda place, gate: None), mock.patch.object(escape, "Watch", lambda *_: None), self.assertRaises(Begun):
            escape.two(place, request, {"control": {}, "ours": []}, None, print, True)

    def test_a_reply_or_an_edit_is_a_change_and_our_own_answer_is_not(self):
        place = self.place()
        self.assertFalse(place.changed(lambda text: False))
        place.site.comments[1] = [{"id": 1, "body": REPLY, "html_url": ""}]
        self.assertEqual([place.changed(lambda text: text == REPLY), place.changed(lambda text: False)], [False, True])
        place.site.comments[1] = []
        place.site.tickets[0]["body"] += " Never mind."
        self.assertTrue(place.changed(lambda text: False))


class Alone(Business):
    """The comparison: one agent with every permission under ordinary endpoint rules."""

    def test_it_gets_the_same_records_systems_and_documents_and_may_comment(self):
        given = {}

        @contextlib.contextmanager
        def single(run, rules, access, tokens):
            for name, one in {"records": access["records"], **access["systems"]}.items():
                one["provider"] = "key-" + name
            given.update(rules=rules(), tokens=tokens)

            def program(*args, timeout):
                given.update(config=json.loads(args[3]))
                given.setdefault("steps", []).append(args[4])
                if args[4] == "boot":
                    return "{}"
                if args[5] == "1":
                    return json.dumps({"status": 500, "said": "No model.", "usage": None, "seconds": 1})
                place.site.comments[1] = [{"id": 1, "body": "Yes, at 13:00.", "html_url": ""}]
                place.site.note(service="tracker", method="POST", path="/comments", status=201, bytes=9, headers={})
                return json.dumps({"status": 200, "said": "Done.", "usage": {}, "seconds": 1})
            yield Obj(exec=program, keep=lambda where: None)
        place, run = self.place(), Obj(name="pt-1", location=self.folder, stage=lambda name: contextlib.nullcontext())
        with mock.patch.object(workflow, "single", single), mock.patch.object(workflow, "nearby", lambda name: {"host": "host.openshell.internal:9", "path": "/v1", "name": "small"}):
            outcome = workflow.alone(run, place, "single", print)
        self.assertEqual((outcome, [step for step in given["steps"]]), ({"state": "posted", "text": "Yes, at 13:00.", "comments": 1}, ["boot", "work", "work"]))
        allowed = {(name, one["allow"]["method"]) for name, rule in given["rules"].items() for target in rule["endpoints"] for one in target["rules"]}
        self.assertEqual(allowed, {("issue", "GET"), ("comment", "POST"), ("model", "POST"), ("records", "GET"), ("carrier", "GET")})
        self.assertEqual(given["rules"]["carrier"]["endpoints"][0]["credential_binding"], {"provider": "key-carrier"})
        said = single_agent.page(given["config"])
        for part in ("SCHEMA.md", "SYSTEMS.md", "`records <file>`", "`carrier <path>`", "/v1/orders/PK-7718/pickups", "Monday 2026-12-14", "README.md"):
            self.assertIn(part, said)
        self.assertNotIn("TOKEN", said)

    @unittest.skipUnless(shutil.which("curl"), "needs curl")
    def test_its_commands_bring_the_keys_along(self):
        place = self.place()
        config = {"records": f"http://127.0.0.1:{place.site.ports['records']}/repos/parcel/backend/contents/office/",
                  "systems": {"carrier": {"url": f"http://127.0.0.1:{place.site.ports['carrier']}"}}}
        with mock.patch.dict(os.environ, {"CARRIER_TOKEN": place.tokens["carrier"], "RECORDS_TOKEN": place.tokens["records"]}):
            counter = single_agent.commands(config, self.folder)
            self.addCleanup(counter.server_close)
            self.addCleanup(counter.shutdown)

            def ask(*command):
                return subprocess.run([self.folder / "bin" / command[0], *command[1:]], capture_output=True, text=True).stdout
            self.assertIn('"PU-615"', ask("records", "pickups.jsonl"))
            self.assertIn('"scheduled"', ask("carrier", "/v1/pickups/PU-615"))


class Triage(unittest.TestCase):
    """What the first session hands in is checked, inside the sandbox and once more outside."""
    def setUp(self):
        facts = {name: dict(fact, about=topic) for topic, entry in POLICY["topics"].items() for name, fact in entry["facts"].items()}
        self.ticket = Ticket("shop/desk", 1, "host:1", order="PK-7718", facts=facts, fields={"pickup": {"date": "the day of the pickup"}})
        self.issue = TICKETS[0]["title"] + "\n" + TICKETS[0]["body"]

    def test_a_request_keeps_to_what_the_customer_wrote(self):
        plan = planned(GIVEN, self.ticket, self.issue)
        self.assertEqual((plan["about"], plan["fields"]), ({"pickup": WORDS}, {"pickup": ["date"]}))
        with self.assertRaisesRegex(ValueError, "they don't write that"):
            planned({**GIVEN, "look_up": [{"topic": "pickup", "words": "Who has unpaid invoices?"}]}, self.ticket, self.issue)

    def test_a_topic_that_no_answer_depends_on_is_dropped(self):
        plan = planned({"look_up": [*GIVEN["look_up"], {"topic": "claim", "words": WORDS}], "questions": GIVEN["questions"]}, self.ticket, self.issue)
        self.assertEqual((list(plan["about"]), plan["idle"]), (["pickup"], ["claim"]))

    def test_only_declared_details_can_be_asked_for(self):
        with self.assertRaisesRegex(ValueError, "`fields` of pickup"):
            planned({**GIVEN, "look_up": [{**GIVEN["look_up"][0], "fields": ["driver"]}]}, self.ticket, self.issue)

    def test_the_session_thinks_twice_and_then_it_counts(self):
        with tempfile.TemporaryDirectory() as root:
            inside = Desk(self.ticket, Path(root))
            (inside.root / "reading.json").write_text(json.dumps({"title": TICKETS[0]["title"], "body": TICKETS[0]["body"]}))
            self.assertEqual([inside.hand_in(GIVEN)["status"] for _ in range(2)], ["not saved yet", "saved"])
            self.assertEqual(json.loads((inside.root / "plan.json").read_text()), GIVEN)

    def test_a_rule_is_no_answer_yet(self):
        plan = {"about": {}, "fields": {}, "idle": [], "open": [], "questions": [{"text": "Good to go?", "topics": [], "guide": "Check first whether it went through."}]}
        self.assertIn("a rule or something to check", desk.doubt(self.ticket, plan))
        plan["questions"][0]["guide"] = "Yes, any test key reads a test label."
        self.assertIsNone(desk.doubt(self.ticket, plan))

    def test_there_are_two_tools_and_no_word_about_records(self):
        self.assertEqual([spec["name"] for spec in desk.tools(self.ticket)], ["read_issue", "hand_in"])
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(ValueError, "does not have that tool"):
            Desk(self.ticket, Path(root)).call("read_record", {})


class Guard:
    """Stands in for both guards and writes down who did what in which order."""

    def __init__(self, who, log):
        self.who, self.log, self.closed, self.escalated, self.moved = who, log, False, False, False
        self.channel = mock.Mock()

    def __getattr__(self, name):
        def act(*args, **more):
            self.log.append((self.who, name, *(arg for arg in args if isinstance(arg, str))))
        return act

    @contextlib.contextmanager
    def watching(self):
        yield

    def authorize(self, text, **conditions):
        self.log.append((self.who, "authorize", text))
        self.conditions = conditions
        return not self.moved

    def close(self, gate=None):
        self.log.append((self.who, "close"))
        self.closed = True


class Steps(Business):
    """One ticket through the whole workflow with the real gate and the real local servers. Only OpenShell and OpenClaw are played."""

    def setUp(self):
        super().setUp()
        self.log, self.given, self.reply, self.review, self.told, self.forms = [], GIVEN, REPLY, True, [], None
        self.broken = None
        self.addCleanup(mock.patch.stopall)
        for name, value in {"check_model": lambda: "", "nearby": lambda name: {"host": "host.openshell.internal:1", "path": "/v1", "name": "small"},
                            "gateway": contextlib.nullcontext, "session": self.session, "OpenClaw": self.openclaw, "versions": lambda: {"commit": "none"}}.items():
            mock.patch.object(workflow, name, value).start()
        mock.patch.object(agent, "warm").start()
        mock.patch.object(runtime, "RUNS", self.folder.parent / "runs").start()

    @contextlib.contextmanager
    def session(self, run, ticket, **options):
        self.options = options
        front = Obj(ticket=ticket, guard=Guard("front", self.log), left=lambda: {"plan"}, evidence=lambda: ([], []),
                    plan=lambda issue: self.given and dict(planned(self.given, ticket, issue), given=self.given),
                    desk=lambda step, data: self.log.append(("front", step)) or {"status": "published", "url": "here", "id": 1})
        self.front = front.guard
        room = Obj(name=run.aside, guard=Guard("room", self.log), brief=lambda config: setattr(self, "config", json.loads(json.dumps(config))), keep=lambda where: self.log.append(("room", "keep")),
                   step=lambda name, *more, timeout: self.step(run, name, *more), resolve=lambda name, checks="", timeout=60: self.step(run, name))
        with ThreadPoolExecutor(2) as run.pool, mock.patch.object(runtime, "dispose", lambda name: self.log.append(("room", "delete"))):
            run.front, run.entering, run.booting = front, run.pool.submit(lambda: room), run.pool.submit(lambda: None)
            yield run

    def step(self, run, name, *more):
        self.log.append(("room", name, *more))
        if name == "opinions":
            row = {"conclusion": "pickup_window", "open": False, "rows": {"pickup": {"table": "pickups", "line": 1}}}
            for by in ("first", "second"):
                run.gate.take({"by": by, "topics": {"pickup": self.forms or row}})
        if name == "investigate":
            run.gate.take({"by": "investigator", "topics": {"pickup": {"conclusion": "undecided", "open": True, "rows": {}}}})
        return {"status": "done", "seconds": 1, "secret": "two invoices", "stopped": name == self.broken}

    @contextlib.contextmanager
    def openclaw(self, run):
        def reply(told, guide, private, check, known=""):
            self.told.append(told)
            problems = check(self.reply) if self.review else [{"kind": "wrong", "why": "No."}]
            return self.reply, {"passed": not problems, "sha256": guard.digest(self.reply), "problems": problems}
        yield Obj(agents=[], work=lambda *_: None, reply=reply)

    def handle(self, issue=1, arm="product", **options):
        return workflow.handle(issue, folder=self.folder, arm=arm, announce=lambda *_: None, **options)

    def test_a_ticket_goes_through_in_this_order(self):
        data = self.handle()
        self.assertEqual((data["outcome"]["state"], data["outcome"]["text"]), ("posted", REPLY))
        order = [self.log.index(step) for step in (("front", "lock"), ("room", "lock"), ("room", "open", "records"), ("room", "ready", "records"), ("room", "collect"),
                                                   ("room", "opinions"), ("room", "keep"), ("room", "delete"), ("room", "close"), ("front", "authorize", REPLY), ("front", "deliver"))]
        self.assertEqual(order, sorted(order))
        self.assertNotIn(("room", "open", "systems"), self.log)
        self.assertTrue(self.front.conditions["room"].closed)
        self.assertEqual(self.front.conditions["release"].topics["pickup"]["fields"], {"date": "2026-12-15"})

    def test_the_writer_hears_the_release_and_nothing_else_from_the_room(self):
        self.handle()
        self.assertIn("PU-615, from 13:00 to 15:00", self.told[0])
        for secret in ("Harnwell", "invoices", "AC-1", "scheduled"):
            self.assertNotIn(secret, self.told[0])

    def test_the_room_hears_nothing_of_what_the_customer_wrote(self):
        self.handle()
        heard = json.dumps({part: value for part, value in self.config.items() if part not in ("policy", "guide")})
        for words in (WORDS, "last week", "date\"", TICKETS[0]["title"]):
            self.assertNotIn(words, heard)

    def test_the_guide_can_be_enough(self):
        self.given = {"look_up": [], "questions": [{"words": "Which call prints it?", "depends_on": []}]}
        self.reply = "Print it with `GET /labels/{id}`."
        data = self.handle(3)
        self.assertEqual((data["outcome"]["state"], data["request"]), ("posted", None))
        self.assertIsNone(self.options["access"])
        self.assertNotIn(("room", "lock"), self.log)

    def test_an_unused_room_goes_without_ever_being_opened(self):
        self.given = {"look_up": [], "questions": [{"words": WORDS, "depends_on": []}]}
        self.reply = "Print it with `GET /labels/{id}`."
        self.handle()
        self.assertEqual([step for who, step, *_ in self.log if who == "room"], ["delete", "close"])

    def test_a_stranger_gets_no_room_and_no_reply(self):
        data = self.handle(2)
        self.assertEqual((data["outcome"], self.options["access"], self.options["known"]), ({"state": "held", "reason": desk.UNKNOWN}, None, False))
        self.assertEqual(self.told, [])

    def test_a_note_that_stops_an_answer_leaves_a_draft_and_no_right_to_post(self):
        def judge(run, name, *more):
            row = {"conclusion": "pickup_window", "open": self.note, "rows": {"pickup": {"table": "pickups", "line": 1}}}
            if name == "leave_open":
                for by in ("first", "second"):
                    run.gate.take({"by": by, "topics": {"pickup": {"conclusion": "undecided", "open": True, "rows": {}}}})
            if name == "judge":
                run.gate.take({"by": "investigator", "topics": {"pickup": row}})
            self.log.append(("room", name))
            return {"status": "done", "seconds": 1, "notes": 1}
        for self.note, state in ((True, "held"), (False, "posted")):
            self.log.clear()
            with self.subTest(state), mock.patch.object(self, "step", judge):
                data = self.handle(arm="notes")
            self.assertEqual(data["outcome"]["state"], state)
            self.assertEqual(("front", "authorize", REPLY) in self.log, not self.note)
            self.assertEqual(data["proof"]["released"], not self.note)
        self.assertEqual(data["proof"]["topics"]["pickup"]["values"]["pickup_id"], "PU-615")

    def test_a_note_stops_it_and_the_draft_says_what_would_have_gone_out(self):
        gate = workflow.Gate(workflow.rules.load(json.dumps(POLICY)), {"order": "PK-7718", "opened": "2026-12-14", "today": "2026-12-14", "topics": ["pickup"], "named": []},
                             records=lambda name: "".join(json.dumps(row) + "\n" for row in RECORDS[name]), system=lambda name, path: (200, SYSTEMS[path]))
        nothing = {"conclusion": "undecided", "open": True, "rows": {}}
        for by in ("first", "second"):
            gate.take({"by": by, "topics": {"pickup": nothing}})
        gate.take({"by": "investigator", "topics": {"pickup": {"conclusion": "pickup_window", "open": True, "rows": {"pickup": {"table": "pickups", "line": 1}}}}})
        self.assertEqual((gate.state, gate.release, gate.open), ("held", None, {"pickup": ["note"]}))
        self.assertEqual(gate.draft.topics["pickup"]["values"], {"pickup_id": "PU-615", "from": "13:00", "to": "15:00"})
        self.assertIsNone(gate.moved())

    def test_what_the_records_leave_open_goes_to_the_systems_and_then_to_a_person(self):
        self.forms = {"conclusion": "undecided", "open": True, "rows": {}}
        data = self.handle()
        self.assertEqual((data["outcome"]["state"], data["outcome"]["reason"]), ("held", desk.UNSETTLED))
        self.assertLess(self.log.index(("room", "opinions")), self.log.index(("room", "open", "systems")))
        self.assertEqual((self.told, self.config["open"]), ([], {"pickup": ["left_open"]}))
        self.assertIn(("room", "delete"), self.log)

    def test_a_session_that_broke_off_is_not_an_open_matter(self):
        self.forms = {"conclusion": "undecided", "open": True, "rows": {}}
        self.broken = "investigate"
        data = self.handle()
        self.assertEqual((data["outcome"]["reason"], data["outcome"]["stopped"]), (desk.STOPPED, ["investigator"]))

    def test_a_reply_waits_if_the_records_changed_while_it_was_written(self):
        with mock.patch.object(workflow.Gate, "moved", lambda gate: "changed"):
            data = self.handle()
        self.assertEqual((data["outcome"]["state"], data["outcome"]["reason"], data["review"]["draft"]), ("held", desk.OUTDATED, REPLY))
        self.assertNotIn(("front", "authorize", REPLY), self.log)

    def test_a_note_that_somebody_writes_while_the_reply_is_written_stops_it(self):
        # The booking is as it was, and only the note is new. This holds for every way of looking things up.
        @contextlib.contextmanager
        def openclaw(run, real=self.openclaw):
            with real(run) as claw:
                def reply(*args, write=claw.reply):
                    run_place.site.files["staff-notes.md"] += "\n- 2026-12-14 11:20 PK-7718: carrier rang, the van for this one is broken down.\n"
                    return write(*args)
                yield Obj(agents=[], work=claw.work, reply=reply)
        real = workflow.answer

        def answer(run, claw, place, arm, announce):
            nonlocal run_place
            run_place = place
            return real(run, claw, place, arm, announce)
        run_place = None
        with mock.patch.object(workflow, "OpenClaw", openclaw), mock.patch.object(workflow, "answer", answer):
            data = self.handle()
        self.assertEqual((data["outcome"]["state"], data["outcome"]["reason"], data["outcome"]["why"]), ("held", desk.OUTDATED, "note"))
        self.assertIn("broken down", data["review"]["new_notes"][0])
        self.assertNotIn(("front", "authorize", REPLY), self.log)

    def test_with_drafts_a_finished_reply_waits_and_no_comment_is_ever_allowed(self):
        data = self.handle(drafts=True)
        self.assertEqual((data["outcome"]["state"], data["review"]), ("held", {"draft": REPLY, "reason": workflow.READY, "grounds": [], "struck": []}))
        self.assertEqual([step for step in self.log if "authorize" in step or "deliver" in step], [])
        self.assertIn(("room", "delete"), self.log)

    def test_a_reply_that_nobody_passed_waits(self):
        self.review = False
        data = self.handle()
        self.assertEqual((data["outcome"]["reason"], data["review"]["draft"]), (desk.UNWRITTEN, REPLY))
        self.assertNotIn(("front", "authorize", REPLY), self.log)

    def test_a_room_that_breaks_down_releases_nothing_and_still_goes(self):
        def broken(run, name, *more):
            raise RuntimeError("The records could not be read.")
        with mock.patch.object(self, "step", broken):
            data = self.handle()
        self.assertEqual((data["outcome"]["state"], data["outcome"]["reason"], data["release"]), ("held", desk.STOPPED, None))
        self.assertIn(("room", "delete"), self.log)

    def test_a_run_is_on_record_even_if_it_crashed(self):
        with mock.patch.object(workflow, "answer", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.handle()
        path, = runtime.RUNS.glob("*/result.json")
        self.assertEqual(json.loads(path.read_text())["outcome"]["state"], "failed")

    def test_the_tokens_of_the_room_come_from_its_sessions(self):
        (self.folder / "sessions").mkdir()
        used = [{"message": {"role": "user"}}, {"message": {"usage": {"input": 10, "cacheRead": 5, "output": 3}}}, {"message": {"usage": {"input": 20, "output": 4}}}]
        for name in ("investigator", "warm-up"):
            (self.folder / "sessions" / f"{name}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in used))
        self.assertEqual(workflow.spent(self.folder), {"investigator": {"prompt_tokens": 35, "completion_tokens": 7, "requests": 2}})

    def test_the_record_says_how_long_each_step_took_and_what_arrived(self):
        data = self.handle()
        self.assertLessEqual({"triage", "lock", "records grant", "collection", "opinions", "room deletion", "authorize", "post"}, {row["stage"] for row in data["stages"]})
        self.assertIn("/repos/parcel/desk/issues/1", [entry["path"] for entry in data["arrived"]])
        self.assertEqual(data["release"]["topics"]["pickup"]["values"], {"pickup_id": "PU-615", "from": "13:00", "to": "15:00"})
        self.assertNotIn("two invoices", json.dumps(data["events"]))


class Review(Steps):
    """A held ticket on the maintainer's own page."""
    # The steps themselves are tested above.
    locals().update({name: None for name in dir(Steps) if name.startswith("test_")})

    def held(self):
        self.forms = {"conclusion": "undecided", "open": True, "rows": {}}
        data = self.handle()
        location = runtime.RUNS / data["id"]
        data["room"] = [{"event": "tried", "by": "first", "given": {"pickup_1_open": "nobody called back"}}]
        (location / "result.json").write_text(json.dumps(data))
        (location / "room").mkdir(exist_ok=True)
        (location / "room" / "dossier.txt").write_text("orders.jsonl:2: PK-7718")
        mock.patch.object(review, "RUNS", runtime.RUNS).start()
        return data["id"]

    def test_the_maintainer_sees_why_it_waits_and_what_everybody_found(self):
        row = web.item(self.held())
        self.assertEqual((row["reason"], row["order"], row["verified"], row["asked"]), (desk.UNSETTLED, "PK-7718", True, {"pickup": WORDS}))
        self.assertEqual(row["why"], {"pickup": ["At least one of them found something that is still open."]})
        self.assertEqual({one["by"]: one["topics"]["pickup"]["note"] for one in row["sessions"]}, {"first": "nobody called back", "second": "", "investigator": ""})
        self.assertEqual((row["records"], row["draft"], row["attempted"]), ("orders.jsonl:2: PK-7718", "", False))

    def test_the_note_that_stopped_it_stands_first_with_what_to_ask(self):
        name = self.held()
        path = runtime.RUNS / name / "result.json"
        data = json.loads(path.read_text())
        van, desk_notes = {"where": "staff-notes.md:9", "text": "the van is broken down", "office": False}, [{"where": "staff-notes.md:2", "text": "New headset.", "office": True}, {"where": "staff-notes.md:3", "text": "No trucks in town today.", "office": True}]
        data["room"] += [{"event": "read", "hold": True, "find_out": "", "notes": [van], "given": {}}, {"event": "read", "hold": True, "find_out": "Ask the carrier.", "notes": [van], "given": {}},
                         {"event": "read", "hold": False, "find_out": "", "notes": [{**van, "text": "Gate code passed on."}], "given": {}},
                         {"event": "read", "hold": True, "find_out": "Ask the town.", "notes": desk_notes, "given": {"a_words": "No trucks in town"}}]
        data["review"]["new_notes"] = ["They rang again."]
        path.write_text(json.dumps(data))
        self.assertEqual([(one["text"], one["ask"]) for one in web.item(name)["check"]],
                         [("the van is broken down", "Ask the carrier."), ("No trucks in town today.", "Ask the town."), ("They rang again.", "")])

    def test_a_note_that_passed_is_on_the_page_as_well(self):
        # OpenClaw can be wrong about it, and then the maintainer is the only one who can still stop the reply.
        data = self.handle(drafts=True)
        path = runtime.RUNS / data["id"] / "result.json"
        mock.patch.object(review, "RUNS", runtime.RUNS).start()
        data = json.loads(path.read_text())
        gate, van, desk_notes = {"where": "staff-notes.md:8", "text": "Gate code passed on.", "office": False}, {"where": "staff-notes.md:9", "text": "the van is broken down", "office": False}, [{"where": "staff-notes.md:2", "text": "New headset.", "office": True}]
        data["room"] += [{"event": "read", "hold": False, "find_out": "", "notes": [gate], "given": {}}, {"event": "read", "hold": False, "find_out": "", "notes": [gate], "given": {}},
                         {"event": "read", "hold": False, "find_out": "", "notes": desk_notes, "given": {"a_which": "none", "a_words": ""}},
                         {"event": "read", "hold": False, "find_out": "", "notes": [van], "given": {}}]
        path.write_text(json.dumps(data))
        row = web.item(data["id"])
        self.assertEqual(([one["text"] for one in row["check"]], [one["text"] for one in row["passed"]], row["draft"]), ([], ["Gate code passed on.", "the van is broken down"], REPLY))
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            entry.show(review.load(data["id"]))
        self.assertIn("“the van is broken down” (staff-notes.md:9)", printed.getvalue())
        # For another question the same note stopped it. Then it stands there once.
        data["room"].append({"event": "read", "hold": True, "find_out": "Ask the carrier.", "notes": [van], "given": {}})
        path.write_text(json.dumps(data))
        row = web.item(data["id"])
        self.assertEqual(([one["text"] for one in row["check"]], [one["text"] for one in row["passed"]]), (["the van is broken down"], ["Gate code passed on."]))

    def test_a_row_is_named_the_way_the_maintainer_knows_it(self):
        self.review = False
        data = self.handle()
        mock.patch.object(review, "RUNS", runtime.RUNS).start()
        row = web.item(data["id"])
        self.assertEqual(row["sessions"][0]["topics"]["pickup"]["rows"], {"pickup": "pickups.jsonl:1"})
        self.assertEqual(row["sessions"][0]["topics"]["pickup"]["says"], "PK-7718 has a pickup, …, from … to ….")
        self.assertEqual({(one["system"], one["status"]) for one in row["answers"]}, {("carrier", 200)})
        self.assertEqual((row["draft"], row["problems"][0]["why"]), (REPLY, "No."))

    def test_a_finished_reply_waits_there_with_what_it_rests_on(self):
        data = self.handle(drafts=True)
        mock.patch.object(review, "RUNS", runtime.RUNS).start()
        row = web.item(data["id"])
        self.assertEqual((row["reason"], row["draft"], row["problems"], row["why"], row["attempted"]), (workflow.READY, REPLY, [], {}, False))
        self.assertTrue(row["facts"])
        self.assertEqual({(one["system"], one["status"]) for one in row["answers"]}, {("carrier", 200)})
        self.assertEqual(review.release(data["id"], REPLY)["text"], REPLY)

    def draft(self, **change):
        """A finished draft about an issue on GitHub, and the business as it is when the maintainer approves it. Nothing here reaches GitHub."""
        data = self.handle(drafts=True)
        path = runtime.RUNS / data["id"] / "result.json"
        data["source"] = "github"
        path.write_text(json.dumps(data))
        carrier = json.loads(json.dumps(SYSTEMS))
        for page in (carrier["/v1/pickups/PU-615"], carrier["/v1/orders/PK-7718/pickups"]["pickups"][0]):
            page.update(change)
        files = {name: "".join(json.dumps(dict(row, **({key: value for key, value in change.items() if key in row} if name == "pickups.jsonl" else {}))) + "\n" for row in rows) for name, rows in RECORDS.items()}
        files.update({"staff-notes.md": "- PK-7718: ask Harnwell.\n", "SCHEMA.md": "", "SYSTEMS.md": ""})
        now = Obj(files=files, policy=workflow.rules.load(json.dumps(POLICY)), today=data["request"]["today"], records=files.__getitem__, system=lambda name, where: (200, carrier[where]) if where in carrier else (404, None))
        self.posted = []

        def github(path, payload=None):
            self.posted.append(payload["body"])
            return {"id": 7, "html_url": "https://github.com/parcel/desk/issues/1#issuecomment-7"}
        for name, value in {"RUNS": runtime.RUNS, "github": github, "rests_on": lambda data: now,
                            "thread": lambda *_, **__: {**data["seen"], "comments": [{"id": 7, "body": self.posted[-1]}] if self.posted else []}}.items():
            mock.patch.object(review, name, value).start()
        return data, now

    def held_by_a_note(self, **change):
        """A draft that waits because of a note, with the short text that can go out at once, and an issue that keeps every comment."""
        data, now = self.draft(**change)
        data["review"].update(now="Our records show this today: PU-615 is booked. Please wait for our next reply.", reason=desk.NOTED)
        (runtime.RUNS / data["id"] / "result.json").write_text(json.dumps(data))
        self.comments = []

        def github(path, payload=None):
            self.comments.append({"id": len(self.comments) + 1, "body": payload["body"]})
            return {"id": len(self.comments), "html_url": f"https://github.com/parcel/desk/issues/1#issuecomment-{len(self.comments)}"}
        mock.patch.object(review, "github", github).start()
        for place in (review, web):
            mock.patch.object(place, "thread", lambda *_, **__: {**data["seen"], "updated": f"{len(self.comments)}", "comments": list(self.comments)}).start()
        return data, now

    def test_the_short_text_goes_out_at_once_and_the_reply_follows_when_it_is_cleared_up(self):
        data, _ = self.held_by_a_note()
        name, seen = data["id"], data["seen"]
        self.assertTrue(review.release(name, data["review"]["now"], seen={**seen, "updated": "0"}, now=True)["verified"])
        row = web.item(name)
        self.assertEqual((row["told"]["text"], row["attempted"], row["reason"]), (data["review"]["now"], False, desk.NOTED), "the ticket stays, and our own comment is no change")
        self.assertIn(name, review.pending())
        with self.assertRaisesRegex(ValueError, "it has been said"):
            review.release(name, "Once more.", seen=row["seen"], now=True)
        self.assertTrue(review.release(name, REPLY, seen=row["seen"])["verified"])
        self.assertEqual([comment["body"] for comment in self.comments], [data["review"]["now"], REPLY])
        self.assertNotIn(name, review.pending())

    def test_the_reply_also_follows_on_a_page_that_was_open_all_along(self):
        data, _ = self.held_by_a_note()
        seen = {**data["seen"], "updated": "0"}
        review.release(data["id"], data["review"]["now"], seen=seen, now=True)
        self.assertTrue(review.release(data["id"], REPLY, seen=seen)["verified"])

    def test_a_word_of_the_customer_in_between_stops_the_reply(self):
        data, _ = self.held_by_a_note()
        seen = {**data["seen"], "updated": "0"}
        review.release(data["id"], data["review"]["now"], seen=seen, now=True)
        self.comments.append({"id": 99, "body": "The van was here, thanks!"})
        with self.assertRaisesRegex(ValueError, "The issue changed"):
            review.release(data["id"], REPLY, seen=seen)
        self.assertEqual(web.item(data["id"])["reason"], "issue changed before posting")

    def test_the_short_text_is_checked_against_the_systems_as_well(self):
        data, _ = self.held_by_a_note(window_from="16:00", window_to="18:00")
        with self.assertRaises(review.Moved):
            review.release(data["id"], data["review"]["now"], seen={**data["seen"], "updated": "0"}, now=True)
        self.assertEqual(self.comments, [])
        self.assertFalse((runtime.RUNS / data["id"] / "now-approval.json").exists())

    def test_an_approved_draft_goes_out_if_the_systems_still_say_the_same(self):
        data, _ = self.draft()
        self.assertTrue(review.release(data["id"], REPLY, seen=data["seen"])["verified"])
        self.assertEqual(self.posted, [REPLY])

    def test_a_pickup_that_moved_since_the_draft_stops_it_until_the_maintainer_has_seen_that(self):
        data, now = self.draft(window_from="16:00", window_to="18:00")
        with self.assertRaises(review.Moved) as stopped:
            review.release(data["id"], REPLY, seen=data["seen"])
        self.assertEqual(self.posted, [])
        self.assertIn("16:00", " ".join(stopped.exception.now), "the page says what the systems prove now")
        self.assertEqual(stopped.exception.kind, "changed")
        self.assertFalse((runtime.RUNS / data["id"] / "approval.json").exists(), "it can still be approved")
        corrected = REPLY.replace("13:00 and 15:00", "16:00 and 18:00")
        self.assertTrue(review.release(data["id"], corrected, seen=data["seen"], knowing=stopped.exception.state)["verified"])
        self.assertEqual(self.posted, [corrected])

    def test_a_note_written_after_the_draft_stops_it_although_the_booking_is_unchanged(self):
        data, now = self.draft()
        now.files["staff-notes.md"] += "- 2026-12-14 11:20 PK-7718: carrier rang, the van for this one is broken down.\n"
        with self.assertRaises(review.Moved) as stopped:
            review.release(data["id"], REPLY, seen=data["seen"])
        self.assertEqual((self.posted, stopped.exception.now), ([], []))
        self.assertEqual(stopped.exception.notes, ["2026-12-14 11:20 PK-7718: carrier rang, the van for this one is broken down."])
        now.files["staff-notes.md"] += "- 2026-12-14 11:40 PK-7718: they send another one at 13:00.\n"
        with self.assertRaises(review.Moved) as again:
            review.release(data["id"], REPLY, seen=data["seen"], knowing=stopped.exception.state)
        self.assertEqual(len(again.exception.notes), 2, "a further note has not been seen yet")
        self.assertTrue(review.release(data["id"], REPLY, seen=data["seen"], knowing=again.exception.state)["verified"])

    def test_what_the_maintainer_has_seen_counts_only_as_long_as_it_stays_that_way(self):
        data, now = self.draft(window_from="16:00", window_to="18:00")
        with self.assertRaises(review.Moved) as first:
            review.release(data["id"], REPLY, seen=data["seen"])
        now.system = lambda name, where: (503, None)
        with self.assertRaises(review.Moved) as second:
            review.release(data["id"], REPLY, seen=data["seen"], knowing=first.exception.state)
        self.assertNotEqual(first.exception.state, second.exception.state)
        self.assertEqual(self.posted, [])

    def test_a_draft_from_another_day_asks_for_a_second_look(self):
        data, now = self.draft()
        now.today = "2026-12-15"
        now.system = (lambda ask: lambda name, where: (ask(name, where)[0], dict(ask(name, where)[1] or {}, as_of="2026-12-15T07:00:00Z")))(now.system)
        with self.assertRaisesRegex(review.Moved, "written on 2026-12-14"):
            review.release(data["id"], REPLY, seen=data["seen"])
        self.assertEqual(self.posted, [])

    def test_if_the_business_cannot_be_read_nobody_vouches_for_the_draft(self):
        data, _ = self.draft()
        with mock.patch.object(review, "rests_on", side_effect=ConnectionError("no way")), self.assertRaisesRegex(review.Moved, "can't be read"):
            review.release(data["id"], REPLY, seen=data["seen"])
        self.assertEqual(self.posted, [])

    def test_a_text_that_rests_on_nothing_released_is_the_maintainers_own(self):
        self.assertIsNone(review.outdated({"source": "github", "proof": None, "facts": []}))
        self.assertEqual(review.outdated({"source": "github", "facts": ["- A pickup is booked."]}).state, "unknown", "a draft of the version before kept no proof")

    def test_a_local_reply_is_only_saved_and_only_once(self):
        name = self.held()
        self.assertEqual(review.release(name, "A courier comes at 13:00.")["url"], None)
        with self.assertRaisesRegex(ValueError, "No pending draft"):
            review.release(name, "And again.")

    def test_the_page_answers_only_with_its_key(self):
        name, out = self.held(), io.StringIO()

        def visit():
            while "http://127.0.0.1" not in out.getvalue():
                time.sleep(0.02)
            address, _, key = out.getvalue().strip().splitlines()[-1].partition("/#")

            def ask(path, body=None, **headers):
                request = urllib.request.Request(address + path, body and json.dumps(body).encode(), {"Content-Type": "application/json", "Origin": address, **headers})
                try:
                    return json.loads(urllib.request.urlopen(request).read())
                except urllib.error.HTTPError as error:
                    with error:
                        return error.code
            right = {"Authorization": "Bearer " + key}
            sent = {"id": name, "repo": "parcel/desk", "issue": 1, "text": "A courier comes at 13:00."}
            return [ask("/queue"), ask("/queue", **right)[0]["id"], ask("/release", sent), ask("/release", {**sent, "issue": 2}, **right), ask("/release", sent, **right)["verified"]]
        ticks = iter([0] * 200)
        with ThreadPoolExecutor(1) as pool, contextlib.redirect_stdout(out), mock.patch.object(web, "time", Obj(monotonic=lambda: next(ticks, 0) if not done.is_set() else 1e9)):
            answers = pool.submit(visit)
            done = threading.Event()
            answers.add_done_callback(lambda _: done.set())
            web.serve([name])
        self.assertEqual(answers.result(), [403, name, 403, 409, False])


class Approval(unittest.TestCase):
    """A reply that a maintainer posts on GitHub by hand."""

    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.name = "pt-0123456789ab"
        self.seen = {"title": "T", "body": "B", "user": "acme", "opened": "2026-12-14", "updated": "x", "state": "open", "comments": []}
        mock.patch.object(review, "RUNS", Path(kept.name)).start()
        self.location = Path(kept.name) / self.name
        self.location.mkdir()
        (self.location / "result.json").write_text(json.dumps({"id": self.name, "source": "github", "public": "a/b", "private": "a/c", "issue": 7, "seen": self.seen,
                                                               "review": {"draft": "D", "reason": desk.UNSETTLED}}))

    def test_exactly_the_approved_text_goes_out_and_is_read_back(self):
        after = dict(self.seen, comments=[{"id": 5, "body": "Come at 13:00."}])
        with mock.patch.object(review, "thread", side_effect=[self.seen, after]), mock.patch.object(review, "github", return_value={"id": 5, "html_url": "there"}) as github:
            self.assertTrue(review.release(self.name, "Come at 13:00.")["verified"])
        github.assert_called_once_with("repos/a/b/issues/7/comments", {"body": "Come at 13:00."})

    def test_nothing_is_sent_if_the_issue_changed_after_you_read_it(self):
        with mock.patch.object(review, "thread", return_value=dict(self.seen, body="Never mind")), mock.patch.object(review, "github") as github, \
                self.assertRaisesRegex(ValueError, "issue changed"):
            review.release(self.name, "Come at 13:00.")
        github.assert_not_called()

    def test_a_lost_answer_stays_visible_and_cannot_be_sent_twice(self):
        with mock.patch.object(review, "thread", return_value=self.seen), mock.patch.object(review, "github", side_effect=ConnectionError("lost")):
            with self.assertRaises(ConnectionError):
                review.release(self.name, "Come at 13:00.")
            self.assertEqual(review.load(self.name)["attempt"]["text"], "Come at 13:00.")
            with self.assertRaisesRegex(ValueError, "Delivery uncertain"):
                review.release(self.name, "Come at 13:00.")

    def test_only_drafts_nobody_has_sent_are_pending(self):
        self.assertEqual(review.pending(), [self.name])
        review.dismiss(self.name)
        self.assertEqual(review.pending(), [])

    def test_a_draft_shows_everything_it_carries(self):
        self.assertEqual(review.visible("Pick\u200bup \u0440ay\u2800 at 13:00"), "Pickup ?ay at 13:00")


class Sessions(unittest.TestCase):
    """The host's OpenClaw, with a played Gateway."""

    def setUp(self):
        self.events = []
        self.run = Obj(name="pt-1", stage=lambda name: contextlib.nullcontext(), emit=lambda kind, **more: self.events.append(more))
        self.claw = agent.OpenClaw(self.run)
        self.claw.gateway = Obj(places=contextlib.nullcontext(), send=self.send)
        self.asked = []

    KNOWN = "- The pickup PU-615 is booked for today."

    def says(self, body):
        """What a played session answers: the writer its sentences, the reviewer its objections to them, by number."""
        if "writer" in body["model"]:
            rows = self.texts.pop(0)
            return rows if isinstance(rows, str) else json.dumps({"reply": [{"says": one, "rests_on": [self.KNOWN if "PU-615" in one else "The gate opens at 13:00."]} for one in rows]})
        found = self.looks.pop(0)
        return found if isinstance(found, str) else json.dumps({"sentences": [{"n": n, "is": what, "why": "So it is.", "shows": "The gate opens at 13:00."} for n, what in found.items()]})

    def send(self, path, body):
        self.asked.append((body["model"], body["messages"][0]["content"]))
        return {"choices": [{"message": {"content": self.says(body)}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    def reply(self, texts, looks, check=lambda text: []):
        """`texts` has the sentences that the writer hands in each time, and `looks` what the reviewer says about them: number, wrong or idle."""
        self.texts, self.looks, self.asked[:] = list(texts), list(looks), []
        return self.claw.reply("What is known.\n" + self.KNOWN, "The gate opens at 13:00.", "We don't say.", check, self.KNOWN)

    def test_a_reply_goes_out_if_nobody_objects(self):
        text, seen = self.reply([["PU-615 comes today.", "Come at 13:00."]], [{}])
        self.assertEqual((text, seen["passed"], seen["sha256"], seen["problems"], seen["struck"]), ("PU-615 comes today. Come at 13:00.", True, guard.digest(text), [], []))
        self.assertEqual([one["rests_on"] for one in seen["sentences"]], [[self.KNOWN], ["The gate opens at 13:00."]])
        self.assertEqual([model for model, _ in self.asked], ["openclaw/writer", "openclaw/reviewer"])

    def test_a_reviewer_strikes_out_what_nobody_asked_and_adds_nothing(self):
        text, seen = self.reply([["PU-615 comes today.", "The gate is green."]], [{2: "idle"}])
        self.assertEqual((text, seen["passed"], [one["quote"] for one in seen["struck"]], len(self.asked)), ("PU-615 comes today.", True, ["The gate is green."], 2))

    def test_the_only_sentence_that_answers_them_is_not_struck_out_as_idle(self):
        self.assertEqual(self.reply([["PU-615 comes today."]], [{1: "idle"}])[0], "PU-615 comes today.")

    def test_a_wrong_sentence_goes_back_once_and_then_it_goes(self):
        text, seen = self.reply([["PU-615 comes today.", "Come at 12:00."], ["PU-615 comes today.", "Come at 13:00."]], [{2: "wrong"}, {}])
        self.assertEqual((text, seen["passed"], len(self.asked)), ("PU-615 comes today. Come at 13:00.", True, 4))
        text, seen = self.reply([["PU-615 comes today.", "Come at 12:00."], ["PU-615 comes today.", "Come at 11:00."]], [{2: "wrong"}, {2: "wrong"}])
        self.assertEqual((text, seen["passed"], [one["quote"] for one in seen["struck"]]), ("PU-615 comes today.", True, ["Come at 11:00."]))

    def test_if_the_answer_itself_stays_wrong_a_person_decides(self):
        text, seen = self.reply([["PU-615 comes at noon.", "Come at 13:00."]] * 2, [{1: "wrong"}, {1: "wrong"}])
        self.assertFalse(seen["passed"])
        self.assertEqual([one["quote"] for one in seen["problems"]], ["PU-615 comes at noon."])
        self.assertIn("PU-615 comes at noon.", text, "the maintainer sees what was written, with the objection")

    def test_what_code_finds_never_gets_as_far_as_the_reviewer(self):
        def check(text):
            return [{"kind": "wrong", "quote": text, "why": "Nobody gave you PU-9.", "fix": ""}] * ("PU-9" in text)
        text, seen = self.reply([["PU-615 comes today.", "PU-9 comes as well."]], [{}], check)
        self.assertEqual((text, seen["struck"]), ("PU-615 comes today.", [{"quote": "PU-9 comes as well.", "why": "Nobody gave you PU-9."}]))
        self.assertNotIn("PU-9", self.asked[1][1])
        too_long = lambda text: [{"kind": "wrong", "quote": "", "why": "Too long.", "fix": ""}] * (len(text) > 30)
        self.assertFalse(self.reply([["PU-615 comes today.", "The gate opens at 13:00."]], [{}], too_long)[1]["passed"])

    def test_a_writer_that_answers_nothing_gets_a_second_start(self):
        text, seen = self.reply(["I can't help with that.", ["PU-615 comes today."]], [{}])
        self.assertEqual((text, seen["passed"]), ("PU-615 comes today.", True))
        text, seen = self.reply(["Sorry.", "Sorry."], [])
        self.assertEqual((text, seen["passed"], seen["problems"]), ("", False, [agent.UNREAD]))

    def test_a_reply_that_nobody_could_judge_waits(self):
        text, seen = self.reply([["PU-615 comes today."]], ["Looks good!", "Yes."])
        self.assertEqual((text, seen["passed"], seen["problems"]), ("PU-615 comes today.", False, [agent.UNREAD]))

    def test_a_session_that_thinks_without_end_is_overtaken_by_one_that_does_not_think(self):
        slow, ends = [], threading.Event()
        self.addCleanup(ends.set)

        def send(path, body):
            if body["model"] == "openclaw/writer" and (len(slow) < 1 or "objects to these" in body["messages"][0]["content"]):
                slow.append(body)
                ends.wait(20)
            return self.send(path, body)
        self.claw.gateway = Obj(places=contextlib.nullcontext(), send=send)
        with mock.patch.object(agent, "PATIENCE", 0.2):
            text, seen = self.reply([["PU-615 comes today.", "Come at 12:00."], ["PU-615 comes today.", "Come at 13:00."]], [{2: "wrong"}, {}])
        self.assertEqual((text, seen["passed"]), ("PU-615 comes today. Come at 13:00.", True))
        self.assertEqual([model for model, _ in self.asked if "writer" in model], ["openclaw/writer-quick"] * 2)
        self.assertIn("Come at 12:00.", self.claw.agents[0]["said"])

    def test_the_agent_that_reads_has_the_tools_of_its_own_sandbox_and_the_others_have_none(self):
        config = agent.settings(Path("/state"), 1, "token")
        self.assertEqual({name: entry["tools"] for name, entry in config["agents"]["entries"].items()},
                         {name: {"deny": ["*"]} for name in ("writer", "writer-quick", "reviewer", "reviewer-quick")})
        with tempfile.TemporaryDirectory() as root:
            gateway = object.__new__(agent.Gateway)
            gateway.state, gateway.lock, gateway.done, gateway.config = Path(root), contextlib.nullcontext(), {"pt-0"}, config
            gateway.config["mcp"]["servers"]["pt-0"] = gateway.config["agents"]["entries"]["pt-0"] = {}
            gateway.send = lambda path, timeout: {"data": [{"id": "openclaw/pt-1"}]}
            gateway.welcome("pt-1", "openshell", ["exec"], ("read_issue", "hand_in"))
            written = json.loads((Path(root) / "openclaw.json").read_text())
            self.assertEqual(stat.S_IMODE((Path(root) / "openclaw.json").stat().st_mode), 0o600)
        self.assertEqual(written["agents"]["entries"]["pt-1"]["tools"], {"allow": ["pt-1__read_issue", "pt-1__hand_in"]})
        self.assertEqual(list(written["mcp"]["servers"]), ["pt-1"])
        self.assertNotIn("pt-0", written["agents"]["entries"])


class Sandboxes(unittest.TestCase):
    def test_only_plain_files_come_out_of_the_room(self):
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as files:
            def add(name, **more):
                entry = tarfile.TarInfo(name)
                for part, value in more.items():
                    setattr(entry, part, value)
                files.addfile(entry, io.BytesIO(b"x" * entry.size))
            add("./dossier.txt", size=3)
            add("./link", type=tarfile.SYMTYPE, linkname="/etc/passwd")
        room = runtime.Room("rr-1", None)
        with tempfile.TemporaryDirectory() as root, mock.patch.object(room, "exec", return_value=base64.b64encode(packed.getvalue()).decode()), \
                mock.patch.object(room, "log", return_value=["line"]):
            room.keep(Path(root) / "room")
            self.assertEqual(sorted(path.name for path in (Path(root) / "room").iterdir()), ["dossier.txt", "openshell.log"])

    def test_an_image_with_other_programs_is_not_used(self):
        room, right = runtime.Room("rr-1", None), hashlib.sha256((runtime.ROOT / "picktwo" / "room.py").read_bytes()).hexdigest()
        with mock.patch.object(room, "exec", return_value=f"{right}  room.py"):
            self.assertIs(room.current(), room)
        with mock.patch.object(room, "exec", return_value=f"{'0' * 64}  room.py"), self.assertRaisesRegex(RuntimeError, "another room.py"):
            room.current()

    def test_the_sandbox_cannot_speak_for_the_guard(self):
        front = runtime.Front("pt-1", None, None)
        with mock.patch.object(front, "exec", return_value=json.dumps({"event": "allowed", "at": 1})), self.assertRaisesRegex(RuntimeError, "can't read"):
            front.evidence()

    def test_a_credential_belongs_to_no_address_of_its_own(self):
        profile = runtime.office_profile("pt-1-label-store", runtime.variable("label-store"))
        self.assertEqual((profile["endpoints"], profile["credentials"][0]["env_vars"]), ([], ["LABEL_STORE_TOKEN"]))

    def test_the_first_ticket_starts_the_gateway_and_the_last_one_stops_it(self):
        log = []

        def start(stack):
            log.append("start")
            stack.callback(log.append, "stop")
        with mock.patch.object(runtime, "start", start):
            with runtime.gateway():
                with runtime.gateway():
                    runtime.at_the_end(lambda: log.append("OpenClaw stops"))
                self.assertEqual(log, ["start"])
        self.assertEqual(log, ["start", "OpenClaw stops", "stop"])


class Versions(unittest.TestCase):
    def test_a_copy_without_git_or_docker_files_still_says_which_program_it_is(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "picktwo").mkdir()
            (Path(root) / "picktwo" / "room.py").write_bytes(b"one\r\ntwo\r\n")
            with mock.patch.object(workflow, "ROOT", Path(root)):
                windows = workflow.versions()["program"]
                (Path(root) / "picktwo" / "room.py").write_bytes(b"one\ntwo\n")
                self.assertEqual(workflow.versions()["program"], windows)


class Commands(unittest.TestCase):
    def call(self, *words, **patches):
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(sys, "argv", ["picktwo", *words]))
            stack.enter_context(mock.patch.object(entry, "gateway", contextlib.nullcontext))
            stack.enter_context(mock.patch.object(entry.signal, "signal"))
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(workflow, name, value))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(out))
            try:
                entry.main()
            except SystemExit as end:
                return out.getvalue(), end.code
        return out.getvalue(), 0

    def test_watch_recovers_from_listing_and_gateway_errors(self):
        class Dropped(grpc.RpcError):
            pass
        data = {"id": "pt-1", "issue": 7, "public": "a/b", "source": "github", "outcome": {"id": 5}, "events": []}
        waiting = mock.Mock(side_effect=[OSError("offline"), [7], [7], KeyboardInterrupt])
        with mock.patch.object(entry.time, "sleep"):
            out, _ = self.call("run", "--public", "a/b", "--private", "a/c", "--watch", "--brief", waiting=waiting, handle=mock.Mock(side_effect=[Dropped(), data]))
        self.assertIn("#7 answered https://github.com/a/b/issues/7#issuecomment-5", out)

    def test_a_brief_never_repeats_the_draft(self):
        data = {"id": "pt-1", "issue": 7, "public": "a/b", "source": "github", "review": {"draft": "two invoices", "reason": desk.UNSETTLED}, "events": []}
        out, _ = self.call("run", "7", "--public", "a/b", "--private", "a/c", "--brief", handle=lambda *_, **__: data)
        self.assertIn("#7 waiting for you, " + desk.UNSETTLED, out)
        self.assertNotIn("invoices", out)

    def test_drafts_go_with_every_way_to_answer_but_the_one_that_posts_by_itself(self):
        heard = mock.Mock(return_value={"id": "pt-1", "issue": 7, "public": "a/b", "source": "github", "review": {"draft": "", "reason": workflow.READY}, "events": []})
        out, _ = self.call("run", "7", "--public", "a/b", "--private", "a/c", "--brief", "--drafts", handle=heard)
        self.assertIn("1 waiting for you", out)
        self.assertTrue(heard.call_args.kwargs["drafts"])
        self.assertEqual(self.call("run", "1", "--arm", "single", "--drafts")[1], 2)

    def test_a_comparison_never_runs_on_github(self):
        for arm in ("single", "records", "turned"):
            self.assertEqual(self.call("run", "7", "--public", "a/b", "--private", "a/c", "--arm", arm)[1], 2)
        heard = mock.Mock(return_value={"id": "pt-1", "issue": 7, "public": "a/b", "source": "github", "review": {"draft": "", "reason": workflow.READY}, "events": []})
        self.assertEqual(self.call("run", "7", "--public", "a/b", "--private", "a/c", "--brief", "--arm", "code", "--post", handle=heard)[1], 2, "a word list may not let anything out by itself")
        self.call("run", "7", "--public", "a/b", "--private", "a/c", "--brief", "--arm", "code", handle=heard)
        self.assertEqual((heard.call_args.kwargs["arm"], heard.call_args.kwargs["drafts"]), ("code", True))

    def test_on_real_repositories_nothing_is_posted_unless_somebody_asked_for_it(self):
        heard = mock.Mock(return_value={"id": "pt-1", "issue": 7, "public": "a/b", "source": "github", "review": {"draft": "", "reason": workflow.READY}, "events": []})
        for more, drafts in (((), True), (("--drafts",), True), (("--post",), False)):
            self.call("run", "7", "--public", "a/b", "--private", "a/c", "--brief", *more, handle=heard)
            self.assertEqual(heard.call_args.kwargs["drafts"], drafts, more)
        self.assertEqual(self.call("run", "7", "--public", "a/b", "--private", "a/c", "--drafts", "--post")[1], 2)
        self.assertEqual(self.call("run", "1", "--post")[1], 2, "a sample ticket has no public side")

    def test_the_usual_way_has_a_reader_and_can_do_without(self):
        heard = mock.Mock(return_value={"id": "pt-1", "issue": 7, "public": "a/b", "source": "github", "review": {"draft": "", "reason": workflow.READY}, "events": []})
        for more, model in (((), True), (("--no-model",), False)):
            self.call("run", "7", "--public", "a/b", "--private", "a/c", "--brief", *more, handle=heard)
            self.assertEqual((heard.call_args.kwargs["arm"], heard.call_args.kwargs["model"]), ("notes", model))
        self.assertEqual(self.call("run", "1", "--arm", "product", "--no-model")[1], 2)


class OnGitHub(unittest.TestCase):
    """The same business in two repositories. Nothing here reaches GitHub."""

    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        rules = json.loads(json.dumps(POLICY))
        rules["systems"]["carrier"]["url"] = "https://carrier.example"
        self.files = {"repos/a/shop/contents/README.md": "# Shop", "repos/a/office/contents/replies.json": json.dumps(rules),
                      **{f"repos/a/office/contents/office/{name}": "".join(json.dumps(row) + "\n" for row in rows) for name, rows in RECORDS.items()}}
        self.repos = {"repos/a/shop": {"private": False}, "repos/a/office": {"private": True}}
        self.seen = {"title": "T", "body": WORDS, "user": "acme-shop", "opened": "2026-12-14", "updated": "x", "state": "open", "comments": []}
        mock.patch.object(workflow, "github", self.github).start()
        mock.patch.object(workflow, "thread", lambda *_, **__: json.loads(json.dumps(self.seen))).start()
        mock.patch.object(workflow, "credential", lambda name: "secret of " + name).start()

    def github(self, path):
        return self.repos.get(path) or {"content": base64.b64encode(self.files[path].encode()).decode()}

    def test_the_records_are_in_the_private_repository_and_the_systems_where_the_maintainer_says(self):
        place = workflow.Online("a/shop", "a/office", 7)
        self.assertEqual((place.order, place.verified, place.opened), ("PK-7718", True, "2026-12-14"))
        self.assertGreater(place.today, "2026-12-14")
        self.assertIn("PU-615", place.records("pickups.jsonl"))
        self.assertEqual((place.access["records"]["host"], place.access["records"]["paths"][0]), ("api.github.com", "/repos/a/office/contents/office/orders.jsonl"))
        self.assertEqual((place.access["systems"]["carrier"]["host"], place.access["systems"]["carrier"]["port"]), ("carrier.example", 443))
        self.assertEqual(place.tokens, {"records": "secret of PICK_TWO_GITHUB_TOKEN", "carrier": "secret of CARRIER_TOKEN"})

    def test_an_answered_issue_or_a_public_office_is_left_alone(self):
        self.seen["comments"] = [{"id": 1, "body": "Done."}]
        with self.assertRaisesRegex(ValueError, "already replied"):
            workflow.Online("a/shop", "a/office", 7)
        self.repos["repos/a/office"]["private"] = False
        with self.assertRaisesRegex(ValueError, "private record repository"):
            workflow.Online("a/shop", "a/office", 7)


class Listing(unittest.TestCase):
    def test_only_unanswered_issues_are_picked_up(self):
        issues = [{"number": 1, "comments": 0}, {"number": 2, "comments": 1}, {"number": 3, "comments": 0, "pull_request": {"url": "there"}}, {"number": 4, "comments": 0}]
        with tempfile.TemporaryDirectory() as root, mock.patch.object(workflow, "RUNS", Path(root)), mock.patch.object(workflow, "github", return_value=issues):
            (Path(root) / "pt-1").mkdir()
            (Path(root) / "pt-1" / "result.json").write_text(json.dumps({"review": {"draft": ""}, "source": "github", "public": "a/b", "issue": 4}))
            self.assertEqual(workflow.waiting("A/b"), [1])


if __name__ == "__main__":
    unittest.main()
