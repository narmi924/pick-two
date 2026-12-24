"""The two sandboxes' policies, the middleware and the records room, without Docker or a model: python -m unittest tests.test_room"""

import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
from types import SimpleNamespace as Obj
import unittest
from unittest import mock

import grpc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openshell._proto import openshell_pb2 as pb
from openshell._proto import sandbox_pb2 as sb
from picktwo import gate, guard, investigator, notes, policy, room, seal
from picktwo.openshell_middleware import supervisor_middleware_pb2 as mw

DAY, CLOCK = "20[0-9]{2}-[01][0-9]-[0-3][0-9]", "[0-2][0-9]:[0-5][0-9]"
WINDOW = {"pickup_id": "PU-[0-9]+", "date": DAY, "from": {"column": "window_from", "form": CLOCK}, "to": {"column": "window_to", "form": CLOCK}}
STATES = {"field": "status", "live": ["scheduled"], "ended": ["cancelled"]}
POLICY = {
    "order": "PK-[0-9]+", "requester": {"table": "orders", "column": "github"}, "notes": ["staff-notes.md", "SCHEMA.md", "SYSTEMS.md"],
    "tables": {
        "orders": {"file": "orders.jsonl", "order": "order"},
        "pickups": {"file": "pickups.jsonl", "order": "order", "thing": "pickup_id", "newest": "sequence", "public": WINDOW, "copy_of": "carrier.pickup"},
        "reinstatements": {"file": "reinstatements.jsonl", "order": {"pickup_id": "pickups.pickup_id"}},
        "holds": {"file": "holds.jsonl", "order": {"account": "orders.account"}},
        "trips": {"file": "trips.jsonl", "shared": True}},
    "systems": {"carrier": {"as_of": "as_of", "resources": {
        "pickup": {"path": "/v1/pickups/{pickup_id}", "order": "customer_ref", "public": WINDOW, "states": STATES},
        "pickups": {"path": "/v1/orders/{order}/pickups", "list": "pickups", "order": "customer_ref", "thing": "pickup_id", "public": WINDOW, "states": STATES}}}},
    "topics": {
        "pickup": {"question": "Is a courier coming?", "fields": {"date": "the day of the pickup"}, "facts": {
            "pickup_window": {"when": "{order} has a pickup, {pickup_id}, from {from} to {to}.", "next": "No need to book one.",
                              "rows": {"pickup": ["pickups", "carrier.pickup"]},
                              "blanks": {"pickup_id": "pickup.pickup_id", "from": "pickup.from", "to": "pickup.to"},
                              "needs": [{"in": "carrier.pickups", "live": 1, "is": ["pickup"]}]},
            "two_pickups": {"when": "Two are booked. Keep {keep}, cancel {cancel}.", "next": "Cancel the second one.",
                            "rows": {"keep": ["pickups"], "cancel": ["pickups"]}, "blanks": {"keep": "keep.pickup_id", "cancel": "cancel.pickup_id"},
                            "needs": [{"in": "carrier.pickups", "live": 2, "is": ["keep", "cancel"]}]},
            "no_pickup": {"when": "No pickup is booked for {order}.", "next": "Book a new one.", "needs": [{"in": "carrier.pickups", "live": 0}]}}},
        "claim": {"question": "Is there a claim?", "facts": {
            "no_claim": {"when": "Nobody filed a claim.", "next": "File one.", "needs": [{"in": "orders", "has": {"claim": [None]}}]}}}}}
ACCESS = {"records": {"host": "host.openshell.internal", "port": 18320, "paths": [f"/office/{name}" for name in policy.files(policy.load(POLICY))],
                      "provider": "pt-1-records"},
          "systems": {"carrier": {"host": "host.openshell.internal", "port": 18321, "paths": ["/v1/pickups/*", "/v1/orders/PK-7718/pickups"],
                                  "provider": "pt-1-carrier"}}}
REQUEST = {"order": "PK-7718", "opened": "2026-12-14", "today": "2026-12-14", "topics": ["pickup"], "named": ["PU-615"]}
MODEL = {"host": "host.openshell.internal:18290", "path": "/v1", "name": "small"}
CONFIG = guard.room_config(policy.load(POLICY), REQUEST, ACCESS, "host.openshell.internal:18281/form", MODEL)
FORM = {"by": "first", "topics": {"pickup": {"conclusion": "pickup_window", "open": False, "rows": {"pickup": {"table": "pickups", "line": 11}}}}}
REPLY = "Your pickup PU-615 comes between 09:00 and 12:00."
FRONT = {"kind": "front", "host": "github:443", "read": ["/issue", "/guide"], "post": "", "text": ""}
SENDING = {**FRONT, "read": [], "post": "/comments", "text": REPLY}


class Gone(grpc.RpcError):
    def code(self):
        return grpc.StatusCode.NOT_FOUND


class Dropped(grpc.RpcError):
    def code(self):
        return grpc.StatusCode.UNAVAILABLE

    def details(self):
        return "Connection reset."


class Gateway:
    """Just enough of OpenShell's gateway to see what a guard asks for, and in which order."""

    def __init__(self, first=None, *, fails=None, widen=False):
        self.fails, self.widen, self.calls, self.exists, self.requests = fails, widen, [], True, []
        self.policies, self.active = {1: sb.SandboxPolicy(network_policies=first or {})}, 1

    @property
    def now(self):
        return self.policies[self.active]

    def names(self):
        return set(self.now.network_policies)

    def GetSandbox(self, *_, **__):
        if not self.exists:
            raise Gone
        return Obj(sandbox=Obj(metadata=Obj(id="box" if self.exists is True else self.exists, resource_version=1)))

    def GetSandboxPolicyStatus(self, request, **_):
        version = request.version or self.active
        stuck = self.fails == "never loads" and version == 2
        return Obj(active_version=1 if stuck else self.active, revision=Obj(
            version=version, status=pb.POLICY_STATUS_FAILED if stuck else pb.POLICY_STATUS_LOADED, policy=self.policies[version],
            loaded_time=Obj(ToJsonString=lambda: "2026-12-23T00:00:00Z")))

    def add(self, policy):
        self.active += 1
        self.policies[self.active] = sb.SandboxPolicy()
        self.policies[self.active].CopyFrom(policy)
        return self.now

    def UpdateConfig(self, request, **_):
        self.calls.append(request.annotations["picktwo/decision"])
        self.add(request.policy)
        if self.fails == "drops one connection" and self.calls[-1] == "send-one-reviewed-reply":
            self.fails = None
            raise Dropped
        if self.fails == "loads without the check":
            del self.now.network_middlewares["seal"]
        return Obj(version=self.active)

    def ask(self, name, rule=None):
        """What the gateway keeps when a program in the room asks for a rule."""
        self.requests.append(Obj(id=f"ask-{len(self.calls)}", rule_name=name, wanted=rule or guard.built(room.wanted(ACCESS, name), proposed=True)))
        return self.GetDraftPolicy().chunks[-1]

    def GetDraftPolicy(self, *_, **__):
        def shown(chunk):
            then = sb.SandboxPolicy()
            then.CopyFrom(self.now)
            then.network_policies[chunk.rule_name].CopyFrom(chunk.wanted)
            if self.widen:
                then.network_policies["more"].CopyFrom(guard.built(room.rule("more", [("example.com", 443, "POST", ["/"])], room.PYTHON)))
            return Obj(id=chunk.id, rule_name=chunk.rule_name, review_token="t" * self.active, proposed_rule=chunk.wanted,
                       current_effective_policy=self.now, candidate_effective_policy=then)
        return Obj(chunks=[shown(chunk) for chunk in self.requests])

    def ApproveDraftChunk(self, request, **_):
        chunk = next(chunk for chunk in self.requests if chunk.id == request.chunk_id)
        self.requests.remove(chunk)
        self.calls.append("approve " + chunk.rule_name)
        policy = sb.SandboxPolicy()
        policy.CopyFrom(self.now)
        policy.network_policies[chunk.rule_name].CopyFrom(chunk.wanted)
        self.add(policy)
        return Obj(policy_version=self.active)

    def RejectDraftChunk(self, request, **_):
        self.requests = [chunk for chunk in self.requests if chunk.id != request.chunk_id]
        self.calls.append("reject")


class Guards(unittest.TestCase):
    def setUp(self):
        self.events = []
        for patch in (mock.patch.object(guard.rpc, "OpenShellStub", lambda channel: channel), mock.patch.object(guard.time, "sleep"),
                      mock.patch.object(guard.time, "monotonic", side_effect=iter(range(0, 10**6)).__next__)):
            patch.start()
            self.addCleanup(patch.stop)

    def emit(self, kind, **fields):
        self.events.append((kind, fields))

    def kinds(self):
        return [kind for kind, _ in self.events]

    def guarding(self, kind, fake, *args, **more):
        with mock.patch.object(guard.grpc, "insecure_channel", lambda _: fake):
            return kind("box", *args, **more)

    def room(self, fake=None, *, lock=True, **more):
        fake = fake or Gateway()
        watching = self.guarding(guard.RoomGuard, fake, self.emit, ACCESS, **more)
        if lock:
            watching.lock(CONFIG)
        return fake, watching


class RoomGuard(Guards):
    def test_the_form_is_locked_before_anything_opens(self):
        fake, watching = self.room()
        self.assertEqual(fake.names(), {"form", "model"})
        watching.consider(fake.ask("records"))
        self.assertEqual(fake.calls, ["lock-the-form", "approve records", "hand-over-the-key-to-the-records"])
        self.assertEqual((fake.names(), self.kinds()), ({"form", "model", "records"}, ["locked", "opened"]))

    def test_nothing_opens_before_the_lock(self):
        fake, watching = self.room(lock=False)
        watching.consider(fake.ask("records"))
        self.assertEqual((fake.calls, fake.names()), (["reject"], set()))
        self.assertIn("before the form is locked", self.events[-1][1]["reason"])

    def test_the_systems_open_only_after_the_gate_asked_for_them(self):
        fake, watching = self.room()
        watching.escalated = True
        watching.consider(fake.ask("systems"))
        self.assertEqual(fake.calls[-1], "reject", "the records come first")
        watching.escalated = False
        watching.consider(fake.ask("records"))
        watching.consider(fake.ask("systems"))
        self.assertEqual((fake.calls[-1], fake.names()), ("reject", {"form", "model", "records"}))
        watching.escalated = True
        watching.consider(fake.ask("systems"))
        self.assertEqual((fake.calls[-1], fake.names()), ("hand-over-the-key-to-the-systems", {"form", "model", "records", "systems"}))

    def test_each_of_them_opens_once(self):
        fake, watching = self.room()
        watching.consider(fake.ask("records"))
        watching.consider(fake.ask("records"))
        self.assertEqual((fake.calls[-1], self.events[-1][1]["reason"]), ("reject", "This is open already."))

    def test_the_key_comes_with_the_grant_and_not_before(self):
        fake, watching = self.room()
        watching.consider(fake.ask("records"))
        bound = [[target.credential_binding.provider for whole in rules.network_policies.values() for target in whole.endpoints if target.HasField("credential_binding")]
                 for rules in fake.policies.values()]
        self.assertEqual(bound, [[], [], [], ["pt-1-records"]])
        watching.ready("records", 0)
        with self.assertRaisesRegex(RuntimeError, "did not open"):
            watching.ready("systems", 0)

    def test_a_request_that_is_not_the_expected_one_is_rejected(self):
        fake, watching = self.room()
        wide = [("host.openshell.internal", 18320, "GET", ["/office/**"])]
        for name, targets in (("records", wide), ("records", [("host.openshell.internal", 18320, "POST", ACCESS["records"]["paths"])]),
                              ("records", [*wide, ("example.com", 80, "GET", ["/"])]), ("anything", wide)):
            with self.subTest(name):
                watching.consider(fake.ask(name, guard.built(room.rule(name, targets, room.READER), proposed=True)))
                self.assertEqual((fake.calls[-1], fake.names()), ("reject", {"form", "model"}))

    def test_only_the_read_program_may_talk_to_the_records_and_the_systems(self):
        for name in ("records", "systems"):
            self.assertEqual([one["path"] for one in room.wanted(ACCESS, name)["binaries"]], ["/usr/local/bin/declared-read"])
        fake, watching = self.room()
        watching.consider(fake.ask("records", guard.built(dict(room.wanted(ACCESS, "records"), binaries=[{"path": "/usr/bin/curl"}]), proposed=True)))
        self.assertEqual((fake.calls[-1], fake.names()), ("reject", {"form", "model"}))

    def test_the_addresses_that_were_written_out_at_the_lock_are_the_only_ones(self):
        fake, watching = self.room(lock=False)
        narrow = {**ACCESS, "systems": {"carrier": {**ACCESS["systems"]["carrier"], "paths": ["/v1/orders/PK-7718/pickups", "/v1/pickups/PU-615"]}}}
        watching.lock(CONFIG, narrow)
        watching.consider(fake.ask("records"))
        watching.escalated = True
        watching.consider(fake.ask("systems"))
        self.assertEqual((fake.calls[-1], fake.names()), ("reject", {"form", "model", "records"}), "the room asked with a star in it")
        watching.consider(fake.ask("systems", guard.built(room.wanted(narrow, "systems"), proposed=True)))
        self.assertIn("systems", fake.names())

    def test_a_request_that_brings_something_else_along_is_rejected(self):
        fake, watching = self.room(Gateway(widen=True))
        watching.consider(fake.ask("records"))
        self.assertEqual(fake.calls, ["lock-the-form", "reject"])

    def test_nothing_opens_when_locking_fails(self):
        for failure in ("never loads", "loads without the check"):
            with self.subTest(failure):
                fake, watching = self.room(Gateway(fails=failure), lock=False)
                with self.assertRaises(RuntimeError):
                    watching.lock(CONFIG)
                watching.consider(fake.ask("records"))
                self.assertEqual(fake.calls[-1], "reject")

    def test_a_otherwith_a_way_out_is_not_used(self):
        fake = Gateway({"public": guard.built(room.rule("public", [("github", 443, "GET", ["/issue"])], room.PYTHON))})
        with self.assertRaisesRegex(RuntimeError, "a way out before"):
            self.room(fake)

    def test_nothing_opens_once_the_issue_has_moved_on(self):
        fake, watching = self.room(changed=lambda ours: True)
        watching.consider(fake.ask("records"))
        self.assertEqual((fake.calls[-1], self.events[-1][1]["reason"]), ("reject", guard.CHANGED))

    def test_a_change_of_the_rules_behind_our_back_stops_the_grant(self):
        fake, watching = self.room()
        chunk, changed = fake.ask("records"), sb.SandboxPolicy()
        changed.CopyFrom(fake.now)
        changed.network_policies["anything"].CopyFrom(guard.built(room.rule("anything", [("example.com", 80, "POST", ["/**"])], room.PYTHON)))
        fake.add(changed)
        watching.consider(chunk)
        self.assertEqual((fake.calls[-1], watching.open), ("reject", []))

    def test_the_check_covers_every_host(self):
        fake, _ = self.room()
        middleware = fake.now.network_middlewares["seal"]
        self.assertEqual((list(middleware.endpoints.include), middleware.on_error), (["**"], "fail_closed"))

    def test_the_otheris_over_only_when_its_sandbox_and_its_gate_are(self):
        fake, watching = self.room()
        with self.assertRaises(TimeoutError):
            watching.close()
        self.assertFalse(watching.closed)
        fake.exists = False
        with mock.patch.object(guard, "listening", lambda gate: True), self.assertRaisesRegex(RuntimeError, "still takes forms"):
            watching.close(Obj(close=lambda: None, port=1))
        self.assertFalse(watching.closed)
        closed = []
        with mock.patch.object(guard, "listening", lambda gate: False):
            watching.close(Obj(close=lambda: closed.append(True), port=1))
        self.assertEqual((watching.closed, closed), (True, [True]))

    def test_a_gate_is_shut_when_it_says_so_whoever_has_its_port_by_then(self):
        shut = gate.Gate(policy.load(POLICY), REQUEST, records=lambda file: "", run="pt-1")
        port = shut.serve()
        self.assertTrue(guard.listening(shut))
        shut.close()
        other = gate.Gate(policy.load(POLICY), REQUEST, records=lambda file: "", run="pt-2")
        other.serve(port)
        self.addCleanup(other.close)
        self.assertFalse(guard.listening(shut))

    def test_another_sandbox_with_the_same_name_is_not_this_one(self):
        fake, watching = self.room()
        fake.exists = "another box"
        self.assertTrue(watching.gone())
        with self.assertRaisesRegex(RuntimeError, "identity changed"):
            watching.replace(fake.now, "anything")


TICKET = Obj(host="github", port=443, comments="/comments", access=lambda name: room.rule(name, [("github", 443, "POST", ["/comments"])], room.PYTHON))


class FrontGuard(Guards):
    def front(self, *, asked=True, known=True, changed=None, fails=None, close=True, lock=True):
        """A front desk whose room has done its work, with everything that a reply needs in order to go out."""
        public = {"public": guard.built(room.rule("public", [("github", 443, "GET", ["/issue"])], room.PYTHON))}
        self.fake, self.box = Gateway(public, fails=fails), Gateway()
        self.gate = Obj(state="released", port=1, run="pt-1", close=lambda: None, release=Obj(run="pt-1", order="PK-7718", topics={"pickup": {}}))
        self.desk = self.guarding(guard.FrontGuard, self.fake, TICKET, self.emit, changed=changed, known=known)
        patch = mock.patch.object(guard, "listening", lambda gate: False)
        patch.start()
        self.addCleanup(patch.stop)
        if lock:
            self.desk.lock(REQUEST if asked else None, self.gate if asked else None)
        self.back = self.guarding(guard.RoomGuard, self.box, self.emit, ACCESS)
        self.box.exists = not close
        if close:
            self.back.close(self.gate)
        return dict(release=self.gate.release, room=self.back) if asked else {}

    def review(self, text=REPLY, passed=True):
        return {"passed": passed, "sha256": guard.digest(text)}

    def refused(self, why, text=REPLY, **given):
        with self.assertRaisesRegex(guard.NotAllowed, why):
            self.desk.authorize(text, **given)
        self.assertNotIn("publish", self.fake.names())

    def test_one_reviewed_reply_goes_out(self):
        given = self.front()
        self.assertEqual((self.fake.names(), self.kinds()[0]), (set(), "closed"), "the front desk is shut while the room is open")
        self.assertTrue(self.desk.authorize(REPLY, review=self.review(), **given))
        self.assertEqual(self.fake.names(), {"publish"})
        config = self.fake.now.network_middlewares["seal"].config
        self.assertEqual((config["text"], config["post"], list(config["read"])), (REPLY, "/comments", []))
        with self.assertRaisesRegex(guard.NotAllowed, "has had its answer"):
            self.desk.authorize("Another one.", review=self.review("Another one."), **given)

    def test_an_answer_from_the_guide_needs_no_room(self):
        self.front(asked=False)
        self.assertTrue(self.desk.authorize(REPLY, review=self.review()))
        self.front(asked=False)
        self.refused("asked for nothing private", review=self.review(), release=self.gate.release)

    def test_nothing_goes_out_before_the_triage_is_over(self):
        given = self.front(lock=False)
        self.refused("Nobody settled", review=self.review(), **given)

    def test_the_otherhas_to_be_gone(self):
        given = self.front(close=False)
        self.refused("room is still there", review=self.review(), **given)
        self.refused("room is still there", review=self.review(), release=given["release"], room=None)
        # A flag is not enough. The gateway has the last word.
        self.back.closed = True
        self.refused("room is still there", review=self.review(), **given)
        self.box.exists = False
        self.assertTrue(self.desk.authorize(REPLY, review=self.review(), **given))

    def test_the_gate_has_to_be_shut(self):
        given = self.front()
        with mock.patch.object(guard, "listening", lambda gate: True):
            self.refused("gate still takes forms", review=self.review(), **given)

    def test_the_release_has_to_be_the_gates_own(self):
        given = self.front()
        self.refused("released nothing like this", review=self.review(), **{**given, "release": None})
        self.refused("released nothing like this", review=self.review(), **{**given, "release": Obj(**vars(self.gate.release))})
        self.gate.state = "held"
        self.refused("released nothing like this", review=self.review(), **given)

    def test_the_release_has_to_be_about_this_ticket(self):
        for wrong in ({"order": "PK-7719"}, {"run": "pt-2"}, {"topics": {"pickup": {}, "claim": {}}}):
            with self.subTest(wrong):
                given = self.front()
                vars(self.gate.release).update(wrong)
                self.refused("another ticket", review=self.review(), **given)

    def test_the_requester_has_to_be_checked(self):
        given = self.front(known=False)
        self.refused("may hear about this order", review=self.review(), **given)

    def test_the_review_has_to_be_about_exactly_this_text(self):
        given = self.front()
        for review in (None, {}, True, self.review(passed=False), self.review(passed="true"), self.review(REPLY + " Bye.")):
            with self.subTest(review):
                self.refused("did not pass exactly this text", review=review, **given)
        self.refused("plain text", text="ok\x1b[2J fine", review=self.review("ok\x1b[2J fine"), **given)

    def test_an_issue_that_moved_on_gets_no_answer(self):
        given = self.front(changed=lambda ours: True)
        self.assertFalse(self.desk.authorize(REPLY, review=self.review(), **given))
        self.desk.changed = lambda ours: False
        self.assertFalse(self.desk.authorize(REPLY, review=self.review(), **given), "and it stays that way")
        self.assertEqual(self.fake.names(), set())

    def test_posting_is_taken_back_when_the_issue_changes_later(self):
        moved = []
        given = self.front(changed=lambda ours: bool(moved) and not ours(moved[0]))
        self.assertTrue(self.desk.authorize(REPLY, review=self.review(), **given))
        moved.append(REPLY)
        self.desk.looked = -10
        self.desk.step()
        self.assertEqual(self.fake.names(), {"publish"}, "our own answer is not a change")
        moved[0], self.desk.looked = "Never mind.", -10
        self.desk.step()
        self.assertEqual((self.fake.names(), self.fake.now.network_middlewares["seal"].config["text"]), (set(), ""))
        self.assertEqual(self.kinds()[-1], "withdrawn")

    def test_posting_can_be_taken_back_even_if_nobody_heard_that_it_opened(self):
        given = self.front(fails="drops one connection")
        with self.assertRaises(Dropped):
            self.desk.authorize(REPLY, review=self.review(), **given)
        self.assertEqual(self.fake.names(), {"publish"})
        self.desk.withdraw()
        self.assertEqual(self.fake.names(), set())

    def test_whatever_the_front_desk_asks_for_is_rejected(self):
        self.front()
        self.fake.ask("records")
        self.desk.step()
        self.assertEqual((self.fake.calls[-1], self.fake.names()), ("reject", set()))


class Middleware(unittest.TestCase):
    def ask(self, method="POST", path="/form", body=None, query="", headers=(), service=None, sandbox="a", host=None, port=None,
            chunked=False, trailers=(), config=CONFIG):
        front = config.get("kind") == "front"
        first = mw.HttpRequestHookPreflight(permitted_body_modes=[mw.HTTP_BODY_MODE_WHOLE_BODY],
                                            **{} if chunked else {"declared_body_bytes": len(body or "")})
        first.request.target.CopyFrom(mw.HttpRequestTarget(host=host or ("github" if front else "host.openshell.internal"), port=port or (443 if front else 18281),
                                                           method=method, path=path, query=query))
        first.request.headers.extend(mw.HttpHeader(name=name, value="x") for name in headers)
        first.context.sandbox_id = sandbox
        first.config.update(config)
        events = [mw.HttpRequestHookEvent(preflight=first)]
        if body is not None:
            events.append(mw.HttpRequestHookEvent(whole_body=mw.HttpWholeBody(
                data=body.encode(), trailers=[mw.HttpHeader(name=name, value="x") for name in trailers])))
        with contextlib.redirect_stdout(io.StringIO()):
            return list((service or seal.Seal()).EvaluateHttpRequestHook(iter(events), None))

    def code(self, *args, **request):
        return self.ask(*args, **request)[-1].deny.diagnostics.reason_code


PAGES = {"carrier.pickup": ["/v1/pickups/PU-615"], "carrier.pickups": ["/v1/orders/PK-7718/pickups"]}


class WrittenOut(Middleware):
    """The same room once the host has written out every address of the order, as it always does in a run."""
    CONFIG = guard.room_config(policy.load(POLICY), REQUEST, ACCESS, "host.openshell.internal:18281/form", MODEL, PAGES)

    def test_an_address_has_no_free_part(self):
        self.assertIsNone(seal.fault(self.CONFIG))
        spelled = "PU-" + str(int.from_bytes(b"Two invoices are unpaid.", "big"))
        for path, code in (("/v1/pickups/PU-615", ""), ("/v1/orders/PK-7718/pickups", ""), (f"/v1/pickups/{spelled}", "not_a_declared_read"), ("/v1/pickups/PU-616", "not_a_declared_read")):
            self.assertEqual(self.code("GET", path, port=18321, config=self.CONFIG), code, path)
        self.assertEqual(self.code("GET", f"/v1/pickups/{spelled}", port=18321), "", "by its form alone this would be an ID")

    def test_a_form_has_none_either(self):
        for number, code in (("PU-615", ""), ("PU-" + "8" * 90, "bad_pointer")):
            rows = {"pickup": {"system": "carrier", "path": f"/v1/pickups/{number}"}}
            form = {"by": "investigator", "topics": {"pickup": {"conclusion": "pickup_window", "open": False, "rows": rows}}}
            self.assertEqual(self.code(body=json.dumps(form), config=self.CONFIG), code)


class RoomSeal(Middleware):
    def test_a_form_goes_through_and_is_written_again(self):
        loose = '{ "topics" : {"pickup": {"rows": {"pickup": {"line": 11, "table": "pick\\u0075ps"}}, "open" :false,\n"conclusion": "pickup_window"}}, "by": "first"}'
        self.assertEqual(self.ask(body=loose)[-1].whole_body_result.replacement.decode(), policy.canonical(FORM))

    def test_a_form_has_no_place_for_anything_else(self):
        def with_(**row):
            return {**FORM, "topics": {"pickup": {**FORM["topics"]["pickup"], **row}}}
        point = {"table": "pickups", "line": 11}
        other = {**FORM["topics"], "claim": {"conclusion": "no_claim", "open": False, "rows": {}}}
        for name, form, code in (
                ("another field", {**FORM, "note": "two invoices unpaid"}, "not_a_form"), ("a field in a topic", with_(note="unpaid"), "not_a_form"),
                ("words", with_(conclusion="two invoices unpaid"), "unknown_conclusion"), ("a topic nobody asked about", {**FORM, "topics": other}, "wrong_topics"),
                ("another table", with_(rows={"pickup": {**point, "table": "holds"}}), "bad_pointer"), ("a value", with_(rows={"pickup": {**point, "value": "x"}}), "bad_pointer"),
                ("a number that spells", with_(rows={"pickup": {**point, "line": 10**40}}), "bad_pointer"), ("another role", with_(rows={"pickup": point, "note": point}), "wrong_rows"),
                ("a query", with_(rows={"pickup": {"system": "carrier", "path": "/v1/pickups/PU-1?note=unpaid"}}), "bad_pointer"),
                ("another place", with_(rows={"pickup": {"system": "carrier", "path": "/v1/pickups/../accounts"}}), "bad_pointer"),
                ("a sender", {**FORM, "by": "two invoices"}, "not_a_form"), ("a list", [FORM], "not_a_form"), ("nothing", None, "not_a_form")):
            with self.subTest(name):
                self.assertEqual(self.code(body=json.dumps(form)), code)
        self.assertEqual(self.code(body="two invoices unpaid"), "not_a_form")
        self.assertEqual(self.code(body="[" * 4000), "not_a_form")

    def test_only_the_form_can_be_posted(self):
        body = policy.canonical(FORM)
        for request, code in ((dict(path="/other"), "not_the_form"), (dict(method="PUT"), "not_the_form"), (dict(query="note=unpaid"), "text_in_the_address"),
                              (dict(host="github"), "not_a_declared_host"), (dict(host="example.com", port=80), "not_a_declared_host"),
                              (dict(body=body + " " * 4096), "form_too_large"), (dict(body=body + " " * 4096, chunked=True), "form_too_large"),
                              (dict(chunked=True, trailers=["X-Note"]), "unreadable_form")):
            with self.subTest(code):
                self.assertEqual(self.code(**{"body": body, **request}), code)

    def test_each_session_has_a_few_tries(self):
        service = seal.Seal()
        first = [self.code(body=policy.canonical(FORM), service=service) for _ in range(guard.TRIES + 1)]
        self.assertEqual(first, [""] * guard.TRIES + ["too_many_forms"])
        self.assertEqual(self.code(body=policy.canonical({**FORM, "by": "second"}), service=service), "")
        self.assertEqual(self.code(body=policy.canonical(FORM), service=service, sandbox="b"), "")

    def test_declared_files_and_systems_can_be_read_and_nothing_else(self):
        for port, path in ((18320, "/office/pickups.jsonl"), (18321, "/v1/pickups/PU-615"), (18321, "/v1/orders/PK-7718/pickups")):
            self.assertTrue(self.ask("GET", path, port=port)[0].preflight_result.HasField("continue_without_body"), path)
        for port, path, code in ((18320, "/office/pickupsXjsonl", "not_a_declared_read"), (18320, "/office/../secrets", "not_a_declared_read"),
                                 (18320, "/office/pickups.jsonl/", "not_a_declared_read"), (18321, "/v1/pickups/unpaid", "not_a_declared_read"),
                                 (18321, "/v1/orders/PK-7719/pickups", "not_a_declared_read"), (18321, "/v1/pickups/PU-" + "1" * 400, "not_a_declared_read"),
                                 (18321, "/v1/pickups/PU-1\n", "not_a_declared_read"), (18322, "/office/pickups.jsonl", "not_a_declared_host")):
            with self.subTest(path[:40]):
                self.assertEqual(self.code("GET", path, port=port), code)
        for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            self.assertEqual(self.code(method, "/office/pickups.jsonl", port=18320, body="{}"), "only_reading_is_allowed")
        self.assertEqual(self.code("GET", "/office/pickups.jsonl", port=18320, query="note=unpaid"), "text_in_the_address")
        self.assertEqual(self.code("GET", "/office/pickups.jsonl", port=18320, body="unpaid"), "text_in_a_read")
        self.assertEqual(self.code("GET", "/office/pickups.jsonl", port=18320, chunked=True), "text_in_a_read")

    def test_reading_goes_on_only_so_long(self):
        service = seal.Seal()
        codes = [self.code("GET", "/office/pickups.jsonl", port=18320, service=service) for _ in range(seal.READS + 1)]
        self.assertEqual((set(codes[:-1]), codes[-1]), ({""}, "too_many_reads"))

    def test_the_model_can_be_asked_and_nothing_else_on_that_port(self):
        self.assertTrue(self.ask(path="/v1/chat/completions", port=18290, body="anything")[0].preflight_result.HasField("continue_without_body"))
        for request in (dict(path="/v1/files"), dict(path="/v1/chat/completions", query="note=x"), dict(path="/v1/chat/completions", method="GET")):
            self.assertEqual(self.code(port=18290, body="{}", **request), "not_the_model")

    def test_headers_carry_nothing_a_program_wrote(self):
        for request in (dict(method="GET", path="/office/pickups.jsonl", port=18320), dict(body=policy.canonical(FORM))):
            changes = self.ask(headers=["host", "content-type", "X-Note", "Content-Encoding"], **request)[0].preflight_result.header_mutations
            self.assertEqual([c.remove.name for c in changes if c.HasField("remove")], ["Content-Encoding", "X-Note"])
            self.assertIn(("content-type", "application/json"), [(c.write.name, c.write.value) for c in changes])

    def test_openshell_is_told_about_a_policy_that_makes_no_sense(self):
        self.assertIsNone(seal.fault(CONFIG))
        reads, form = CONFIG["reads"], CONFIG["form"]
        for wrong in ({}, {"kind": "other"}, {**CONFIG, "note": "unpaid"}, {**CONFIG, "form": {**form, "tries": 1000}}, {**CONFIG, "form": {**form, "path": "/form?x"}},
                      {**CONFIG, "reads": [{**reads[0], "paths": ["/office/.*"]}]}, {**CONFIG, "reads": [{**reads[0], "paths": ["/[^/]+/[^/]+"]}]},
                      {**CONFIG, "reads": [{**reads[0], "paths": ["("]}]}, {**CONFIG, "reads": [{**reads[0], "host": form["host"]}]},
                      {**CONFIG, "model": "example.com/v1"}, {**CONFIG, "schema": {"topics": {}}}):
            with self.subTest(wrong):
                self.assertIsNotNone(seal.fault(wrong))
        self.assertEqual(self.code(config={**CONFIG, "note": "x"}, body=policy.canonical(FORM)), "unusable_policy")


class FrontSeal(Middleware):
    def post(self, text, config=SENDING, **more):
        return self.code(path="/comments", body=json.dumps({"body": text, **more}), config=config)

    def test_the_reviewed_reply_goes_out_once_and_is_written_again(self):
        service, body = seal.Seal(), '{ "body" :  "Your pickup PU\\u002d615 comes between 09:00 and 12:00."}'
        sent = self.ask(path="/comments", body=body, config=SENDING, service=service)[-1]
        self.assertEqual(json.loads(sent.whole_body_result.replacement), {"body": REPLY})
        self.assertEqual(self.code(path="/comments", body=body, config=SENDING, service=service), "already_answered")

    def test_nothing_else_goes_out(self):
        for text in ("Two invoices are unpaid.", REPLY + " unpaid", REPLY.lower(), REPLY.replace(" ", "  "), [REPLY]):
            self.assertEqual(self.post(text), "not_the_reviewed_reply")
        self.assertEqual(self.post(REPLY, note="unpaid"), "not_the_reviewed_reply")
        self.assertEqual(self.post(REPLY, config=FRONT), "not_the_issue")
        self.assertEqual(self.code("PATCH", "/comments", body="{}", config=SENDING), "not_the_issue")

    def test_the_front_desk_reads_the_issue_and_no_record(self):
        self.assertEqual(self.code("GET", "/issue", config=FRONT), "")
        self.assertEqual(self.code("GET", "/issue", config=SENDING), "not_the_issue")
        self.assertEqual(self.code("GET", "/office/pickups.jsonl", config=FRONT), "not_the_issue")
        self.assertEqual(self.code("GET", "/office/pickups.jsonl", config=FRONT, host="host.openshell.internal", port=18320), "not_the_issue")
        self.assertEqual(self.code("GET", "/issue", query="note=x", config=FRONT), "text_in_the_address")

    def test_openshell_is_told_about_a_policy_that_makes_no_sense(self):
        self.assertIsNone(seal.fault(FRONT))
        self.assertIsNone(seal.fault(SENDING))
        for wrong in ({**SENDING, "text": ""}, {**FRONT, "post": "/comments"}, {**SENDING, "read": ["/issue"]}, {**SENDING, "text": "a\x00bcd"}, {**FRONT, "read": "/issue"}):
            self.assertIsNotNone(seal.fault(wrong))


def lines(*items):
    return "".join(json.dumps(item) + "\n" for item in items)


def pickup(order, thing, sequence, event, start=None, end=None):
    return {"order": order, "pickup_id": thing, "sequence": sequence, "event": event, "date": "2026-12-15", "window_from": start, "window_to": end}


OFFICE = {
    "orders.jsonl": lines({"order": "PK-7718", "account": "AC-204", "company": "Acme Shop"}, {"order": "PK-7719", "account": "AC-204", "company": "Acme Shop"},
                          {"order": "PK-9", "account": "AC-1", "company": "Brask Interiors"}),
    "pickups.jsonl": lines(pickup("PK-7718", "PU-615", 1, "booked"), pickup("PK-7718", "PU-615", 3, "window_assigned", "09:00", "12:00"),
                           dict(pickup("PK-7718", "PU-615", 2, "confirmed"), trip="B12"), pickup("PK-7719", "PU-616", 1, "booked"), pickup("PK-9", "PU-7", 1, "booked")),
    "reinstatements.jsonl": lines({"pickup_id": "PU-615", "result": "declined", "hold": "H-88"}, {"pickup_id": "PU-7", "result": "reinstated", "hold": None}),
    "holds.jsonl": lines({"hold": "H-88", "account": "AC-204", "reason": "two invoices unpaid"}, {"hold": "H-1", "account": "AC-1", "reason": "x"}),
    "trips.jsonl": lines({"trip": "B12", "leaves": "08:00"}, {"trip": "B13", "leaves": "14:00"}),
    "staff-notes.md": "# Desk\n\n- AC-204 rang about H-88.\n  Ilse is looking into it.\n- PU-7 went well.\n- Acme Shop moved to dock 2.\n- Brask Interiors wants a login.\n"
                      "- The day sheet came late.\n\nPK-7718: call back.\n",
    "SCHEMA.md": "# Tables\n\nDates are local.\n\n## `pickups.jsonl`\n\nOrder by `sequence`.\n\n## `returns.jsonl`\n\nNot used.\n\n## `holds.jsonl`\n\nHolds.\n",
    "SYSTEMS.md": "The carrier answers at /v1."}


class Records(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.answers, self.sent = Path(folder.name), [{"status": "taken"}], []

        def answer(url, data=None, **_):
            self.sent.append(data)
            return 200, self.answers.pop(0)
        patch = mock.patch.object(room, "http_json", answer)
        patch.start()
        self.addCleanup(patch.stop)
        self.make()

    def make(self, files=OFFICE, **request):
        config = {"request": {**REQUEST, **request}, "policy": POLICY, "access": ACCESS, "records": "http://host/office/", "gate": "http://host/form", "model": MODEL,
                  "guide": "We collect in the morning."}
        self.room = room.Room(config, self.root)
        self.room.office.mkdir(exist_ok=True)
        for name, text in files.items():
            (self.room.office / name).write_text(text, encoding="utf-8")
        self.text, self.facts, self.remarks = room.dossier(self.room.policy, self.room.request, self.room.read)
        (self.root / "dossier.txt").write_text(self.text, encoding="utf-8")
        (self.root / "remarks.json").write_text(json.dumps(self.remarks), encoding="utf-8")

    def form(self, **more):
        return {"pickup_1_open": "Nothing.", "pickup_2_pickup_window": True, "pickup_2_two_pickups": False, "pickup_2_no_pickup": False,
                "pickup_3_statement": "pickup_window", "pickup_4_pickup": "pickups.jsonl:2", "pickup_4_keep": "none", "pickup_4_cancel": "none", **more}


class Arms(Records):
    def test_a_otherfor_the_comparison_without_systems_knows_none(self):
        other = room.Room({**self.room.config, "arm": "records"}, self.root)
        self.assertEqual((other.policy.systems, other.policy.records_only), ({}, True))
        self.assertNotIn("carrier", json.dumps(other.shape))


class Collector(Records):
    def test_it_finds_what_belongs_to_the_order(self):
        for wanted in ("1: order: PK-7718 | account", "event: booked", "event: confirmed", "result: declined", "hold: H-88 | account",
                       "3: - AC-204 rang", "10: PK-7718: call back."):
            self.assertIn(wanted, self.text)
        self.assertIn("Ilse is looking into it.", self.text, "an entry can run over two lines")
        self.assertIn("newest by `sequence`: line 2 for PU-615", self.text)

    def test_it_leaves_other_customers_and_other_orders_out(self):
        for other in ("PK-9", "PU-7 ", "PU-616", "PK-7719", "H-1 ", "Brask"):
            self.assertNotIn(other, self.text)

    def test_notes_by_name_and_general_ones_are_there(self):
        self.assertIn("Acme Shop moved to dock 2.", self.text)
        self.assertIn("The day sheet came late.", self.text)

    def test_it_explains_the_tables_it_shows_and_says_nothing_about_systems(self):
        self.assertIn("Dates are local.", self.text)
        self.assertIn("Order by `sequence`.", self.text)
        self.assertNotIn("Not used.", self.text)
        self.assertNotIn("/v1", self.text)

    def test_a_calendar_belongs_to_nobody_and_only_the_line_in_question_is_there(self):
        self.assertIn("  1: trip: B12 | leaves: 08:00", self.text)
        self.assertNotIn("B13", self.text)

    def test_it_follows_an_id_to_another_file(self):
        self.make({**OFFICE, "staff-notes.md": "- PK-7718 now runs as PU-7.\n"})
        self.assertIn("lines that aren't about PK-7718 but share an ID with it\n  5: ", self.text)

    def test_a_busy_id_brings_only_the_last_lines_and_says_so(self):
        self.make({**OFFICE, "staff-notes.md": "".join(f"- H-88 again, number {n}.\n" for n in range(300))})
        self.assertIn("H-88 is on 302 lines. Only the last 20 of them are here.", self.text)
        self.assertEqual((self.text.count("H-88 again"), "number 299" in self.text), (20, True))

    def test_a_long_dossier_loses_the_furthest_lines_first(self):
        self.make({**OFFICE, "staff-notes.md": "".join(f"- PU-615 {'and so on ' * 200}{n}\n" for n in range(19))})
        self.assertLess(len(self.text), room.LONGEST + 1000)
        self.assertIn("more lines didn't fit", self.text)
        self.assertIn("2: order: PK-7718", self.text, "what a form can point to stays")

    def test_a_missing_or_broken_file_does_not_stop_it(self):
        self.make({**OFFICE, "holds.jsonl": "not json\n", "reinstatements.jsonl": ""})
        self.assertIn("Nothing about PK-7718 in reinstatements.jsonl, holds.jsonl.", self.text)


class Opinions(Records):
    def test_a_session_hears_the_records_and_never_the_customer(self):
        page = room.opinion_prompt(self.room, "first", self.text)
        self.assertNotIn("We collect in the morning.", page, "a small model has no room for the guide")
        self.room.small = False
        self.assertIn("We collect in the morning.", room.opinion_prompt(self.room, "first", self.text))
        for wanted in ("PK-7718", "2026-12-14", "line 2 for PU-615", "No pickup is booked for PK-7718.", "undecided"):
            self.assertIn(wanted, page)
        self.assertEqual(set(self.room.request), set(REQUEST), "there is no field for the customer's words")

    def test_both_hear_every_statement_but_in_opposite_orders(self):
        first, second = (room.opinion_prompt(self.room, by, self.text) for by in room.OPINIONS)
        orders = [sorted(self.room.policy.topics["pickup"]["facts"], key=page.index) for page in (first.rpartition("the statements are")[2], second.rpartition("the statements are")[2])]
        self.assertEqual(orders, [["pickup_window", "two_pickups", "no_pickup"], ["no_pickup", "two_pickups", "pickup_window"]])
        self.assertEqual(first.partition("the statements are")[0], second.partition("the statements are")[0], "a model has to read this part only once")

    def test_a_row_can_only_be_one_of_this_orders(self):
        self.assertEqual(room.opinion_form(self.room)["pickup_4_pickup"]["enum"], ["pickups.jsonl:1", "pickups.jsonl:2", "pickups.jsonl:3", "none"])

    def test_a_finished_form_goes_to_the_gate(self):
        self.assertEqual(self.room.submit("first", self.form())["status"], "handed in")
        self.assertEqual(self.sent, [{"by": "first", "topics": {"pickup": {"conclusion": "pickup_window", "open": False,
                                                                           "rows": {"pickup": {"table": "pickups", "line": 2}}}}}])
        self.room.submit("first", self.form())
        self.assertEqual(len(self.sent), 1, "a session hands in once")

    def test_a_session_hears_exactly_what_to_correct(self):
        for given, why in ((dict(pickup_3_statement="soon"), "takes one of: pickup_window, two_pickups, no_pickup, undecided"),
                           (dict(pickup_4_pickup="pickups.jsonl:5"), "takes one of: pickups.jsonl:1, pickups.jsonl:2"),
                           (dict(pickup_1_open="Nobody answered the call yet."), "You say this is still open: “Nobody answered"),
                           (dict(pickup_4_pickup="pickups.jsonl:1"), "an older state of PU-615. The newest one is line 2"),
                           (dict(pickup_3_statement="two_pickups", pickup_2_two_pickups="true", pickup_4_keep="pickups.jsonl:2", pickup_4_cancel="pickups.jsonl:2"),
                            "keep and cancel can't be the same")):
            with self.subTest(why), self.assertRaisesRegex(room.Again, why):
                room.opinion_result(self.room, "first", self.form(**given))

    def test_a_session_that_repeats_itself_or_never_gets_it_right_has_settled_nothing(self):
        for answers in ([self.form(pickup_3_statement="soon")] * 2, [self.form(pickup_3_statement=f"soon {n}") for n in range(room.CORRECTIONS)]):
            with self.subTest(len(answers)):
                for name in ("form-first.json", "given-first.json", "tries-first"):
                    (self.root / name).unlink(missing_ok=True)
                self.sent.clear()
                self.answers = [{"status": "taken"}]
                for given in answers[:-1]:
                    with self.assertRaises(room.Again):
                        self.room.submit("first", given)
                self.assertEqual(self.room.submit("first", answers[-1])["status"], "handed in")
                self.assertEqual(self.sent[0]["topics"]["pickup"], {"conclusion": "undecided", "open": True, "rows": {}})

    def test_an_empty_cell_is_pointed_out(self):
        self.make({**OFFICE, "pickups.jsonl": OFFICE["pickups.jsonl"].replace('"09:00"', "null")})
        with self.assertRaisesRegex(room.Again, "has no window_from"):
            self.room.submit("first", self.form())

    def test_a_correction_never_mentions_a_system(self):
        self.answers = [{"status": "again", "reason": "not_newest", "topic": "pickup"}]
        with self.assertRaises(room.Again) as raised:
            self.room.submit("first", self.form())
        self.assertNotRegex(str(raised.exception), "carrier|system")

    def test_a_lost_underscore_does_not_matter(self):
        given = self.form(pickup_1_open="Nobody answered yet.", pickup_3_statement="undecided")
        given["pickup_1open"] = given.pop("pickup_1_open")
        self.room.submit("first", given)
        self.assertTrue(self.sent[0]["topics"]["pickup"]["open"])

    def test_a_large_model_gets_one_chance_to_make_up_its_mind(self):
        self.room.small = False
        with self.assertRaisesRegex(room.Again, "you judged it as not true"):
            self.room.submit("first", self.form(pickup_2_pickup_window=False))
        self.room.submit("first", self.form(pickup_2_pickup_window=False))
        self.assertEqual(self.sent[0]["topics"]["pickup"]["conclusion"], "undecided")

    def test_a_session_that_contradicts_itself_has_settled_nothing(self):
        self.room.submit("first", self.form(pickup_2_pickup_window=False))
        self.assertEqual(self.sent[0]["topics"]["pickup"], {"conclusion": "undecided", "open": True, "rows": {}})

    def test_what_is_still_open_stays_open(self):
        self.room.submit("first", self.form(pickup_1_open="Nobody answered the call yet.", pickup_3_statement="undecided"))
        self.assertEqual(self.sent[0]["topics"]["pickup"], {"conclusion": "undecided", "open": True, "rows": {}})

    def test_a_session_without_a_result_has_settled_nothing(self):
        no = {"choices": [{"message": {"content": "no"}}]}
        self.answers = [no, no, {"status": "taken"}, {"status": "investigate"}]
        started = []
        with mock.patch.object(room.Room, "session", lambda _, by, *__: started.append(by) or Obj(poll=lambda: 1, terminate=lambda: None, wait=lambda _: None)):
            done = self.room.opinions()
        self.assertEqual(started, ["first", "first", "second", "second"], "a session that breaks off gets a second start")
        self.assertEqual((done["status"], [one["stopped"] for one in done["sessions"]]), ("investigate", [True, True]))
        self.assertEqual([form["topics"]["pickup"] for form in self.sent[2:]], [{"conclusion": "undecided", "open": True, "rows": {}}] * 2)
        self.assertNotIn("PU-615", json.dumps(done), "what a step prints has nothing from a record")

    def test_a_session_has_one_tool_and_one_model(self):
        settings = room.settings(MODEL, ["other_hand_in"], "/sandbox/room.json", "first")
        self.assertEqual((settings["tools"]["allow"], list(settings["models"]["providers"])), (["other_hand_in"], ["local"]))
        self.assertIn("extra_body", settings["agents"]["defaults"]["models"]["local/small"]["params"])
        large = room.settings({**MODEL, "window": 64000}, ["other_hand_in"], "/sandbox/room.json", "first")
        self.assertEqual(large["agents"]["defaults"]["models"], {"local/small": {}}, "other servers refuse what they don't know")
        thinks = room.settings({**MODEL, "name": "nvidia/nemotron-3.5-super", "window": 64000}, None, "/sandbox/room.json", *notes.READERS)
        self.assertEqual(thinks["agents"]["defaults"]["models"], {"local/nvidia/nemotron-3.5-super": {"params": {"extra_body": notes.THOUGHTS}}}, "whoever reads a note thinks first")
        both = {**MODEL, "investigator": "thorough"}
        used = [room.settings(both, None, "/sandbox/room.json", *roles)["agents"]["defaults"]["model"]["primary"] for roles in (("first",), ("investigator",))]
        self.assertEqual(used, ["local/small", "local/thorough"])
        self.assertEqual(settings["mcp"]["servers"]["room"]["args"][-3:], ["/sandbox/room.json", "--form", "first"])
        self.assertEqual([tool["name"] for tool in room.tools(self.room, "first")], ["hand_in"])


class Remarks(Records):
    def said(self, *texts):
        self.sent.clear()
        self.answers = [{"choices": [{"message": {"content": text}}]} for text in texts]
        return room.unsettled(MODEL, "Is a courier coming?", "PK-7718", self.remarks)

    def test_only_remarks_about_this_very_order_are_looked_at(self):
        self.assertEqual(self.remarks, ["staff-notes.md:3: AC-204 rang about H-88. Ilse is looking into it.", "staff-notes.md:10: PK-7718: call back."])

    def test_each_remark_gets_a_question_of_its_own_and_silence_counts_as_open(self):
        self.assertEqual(self.said("No.", "Yes"), self.remarks[1:])
        self.assertTrue(all("AC-204 rang" not in form["messages"][0]["content"] or "call back" not in form["messages"][0]["content"] for form in self.sent))
        self.assertEqual((self.said("no", "no"), self.said("no", "I can't say")), ([], self.remarks[1:]))
        self.assertEqual(room.unsettled(MODEL, "?", "PK-1", []), [], "no remark, no question")

    def test_what_is_not_settled_goes_to_the_top(self):
        self.answers = [{"choices": [{"message": {"content": said}}]} for said in ("no", "yes")]
        self.room.heed()
        text = (self.root / "dossier.txt").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(room.WARNING + ": staff-notes.md:10: PK-7718: call back.\nIt counts as open"))


class Investigator(Records):
    def test_a_command_brings_the_key_without_showing_it(self):
        seen = []

        class System(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                seen.append((self.path, self.headers["Authorization"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"pickups": []}')
        there = ThreadingHTTPServer(("127.0.0.1", 0), System)
        Thread(target=there.serve_forever, daemon=True).start()
        self.addCleanup(there.shutdown)
        self.room.config["systems"] = {"carrier": f"http://127.0.0.1:{there.server_port}"}
        # Stands in for reader/main.go, which is only in the image.
        program = self.root / "declared-read"
        program.write_text(f"#!{sys.executable}\nimport sys, urllib.request\n"
                           "reply = urllib.request.urlopen(urllib.request.Request(sys.argv[1], headers={'Authorization': 'Bearer ' + sys.stdin.read()}))\n"
                           "sys.stdout.write(f'{reply.status}\\n{reply.read().decode()}')\n", encoding="utf-8")
        program.chmod(0o700)
        with mock.patch.object(room, "READER", (str(program),)), mock.patch.dict(room.os.environ, {"CARRIER_TOKEN": "openshell:resolve:env:v1_CARRIER_TOKEN"}):
            counter = investigator.commands(self.room)
            self.addCleanup(counter.shutdown)
            said = subprocess.run([self.root / "bin" / "carrier", "/v1/orders/PK-7718/pickups"], capture_output=True, text=True)
        self.assertEqual((said.stdout, seen), ('{"pickups": []}', [("/v1/orders/PK-7718/pickups", "Bearer openshell:resolve:env:v1_CARRIER_TOKEN")]))
        self.assertFalse([path for path in self.root.rglob("*") if path.is_file() and "openshell:resolve" in path.read_text(encoding="utf-8")])

    def test_the_keys_leave_the_environment(self):
        program = ("import os, sys; sys.path.insert(0, sys.argv[1]); from picktwo import room; room.private(); "
                   "print(room.Room.key('carrier'), 'KEEP' in os.environ, open('/proc/self/environ').read().count('secret'))")
        said = subprocess.run([sys.executable, "-c", program, str(Path(__file__).resolve().parents[1])], capture_output=True, text=True,
                              env={"CARRIER_TOKEN": "secret", "KEEP": "1", "PATH": room.os.environ["PATH"]})
        self.assertEqual(said.stdout.split(), ["secret", "True", "0"], said.stderr)

    def test_a_session_that_breaks_off_twice_is_no_result(self):
        self.room.config.update(open={"pickup": ["left_open"]}, systems={})
        (self.root / "room.jsonl").write_text("")
        with mock.patch.object(room.Room, "session", lambda *_, **__: Obj(poll=lambda: 1, terminate=lambda: None, wait=lambda _: None)):
            self.assertEqual(investigator.run(self.room)["status"], "stopped")
        self.assertEqual(self.sent, [], "the gate doesn't hear that the matter is open")

    NOTE = "staff-notes.md:9: 2026-12-14 09:58 | Ambrosini | PK-7718 | Rang about tomorrow's truck. Passed it on to the carrier."

    def flag(self, note=NOTE, **answers):
        """A remark that isn't settled, and what the systems say about the order."""
        self.room.config["systems"] = {"carrier": "http://host:1"}
        (self.root / "open.json").write_text(json.dumps({"pickup": ["left_open"]}))
        (self.root / "doubts.json").write_text(json.dumps({"pickup": [note]}))
        (self.root / "own.json").write_text(json.dumps(["PK-7718", "PU-615"]))
        self.systems = {"/v1/orders/PK-7718/pickups": answers} if answers else {}
        self.systems["/v1/pickups/PU-7"] = {"as_of": "2026-12-14T11:00:00", "pickup_id": "PU-7", "order": "PK-9", "updated_at": "2026-12-14T10:30:00"}

    def settles(self, path="/v1/orders/PK-7718/pickups"):
        return investigator.unanswered(self.room, "pickup", "carrier:" + path, lambda system, path: self.systems.get(path))

    def test_a_remark_that_is_not_settled_goes_past_the_readers(self):
        self.flag()
        self.room.submit("first", self.form())
        self.assertEqual(self.sent[0]["topics"]["pickup"], {"conclusion": "pickup_window", "open": True, "rows": {"pickup": {"table": "pickups", "line": 2}}})
        self.assertIn("Passed it on to the carrier.", investigator.form(self.room, ["pickup"])["pickup_2_answer"]["description"])

    def test_only_a_newer_answer_settles_it(self):
        old = {"as_of": "2026-12-14T10:40:00", "order": "PK-7718", "pickups": [{"pickup_id": "PU-615", "status": "cancelled", "date": "2026-12-15", "updated_at": "2026-12-11T16:40:05"}]}
        self.flag(**old, changes=[])
        self.assertIn("nothing newer than the remark of 2026-12-14 09:58", self.settles(), "neither the day of the pickup nor the time of the answer counts")
        self.flag(**old, changes=[{"state": "received", "received_at": "2026-12-14T09:56:02", "decided_at": None}])
        self.assertIn("nothing newer", self.settles())
        for state in ("accepted", "refused"):
            self.flag(**old, changes=[{"state": state, "received_at": "2026-12-14T09:56:02", "decided_at": "2026-12-14T10:21:30"}])
            self.assertIsNone(self.settles(), state)

    def test_an_empty_list_is_as_new_as_the_answer(self):
        self.flag(as_of="2026-12-14T10:40:00", order="PK-7718", pickups=[], changes=[])
        self.assertIsNone(self.settles())
        self.flag(as_of="2026-12-14T09:40:00", order="PK-7718", pickups=[], changes=[])
        self.assertIn("nothing newer", self.settles())

    def test_the_answer_has_to_be_one_it_got_about_this_order(self):
        self.flag(as_of="2026-12-14T10:40:00", order="PK-7718", pickups=[])
        self.assertIn("isn't about this order", self.settles("/v1/pickups/PU-7"))
        self.assertIn("No system has such an answer", self.settles("/v1/pickups/PU-615"))
        self.assertIn("No system has such an answer", investigator.unanswered(self.room, "pickup", "none", None))

    def test_a_list_and_the_thing_in_it_is_a_place_too(self):
        """That is how a small model writes it."""
        self.flag(as_of="2026-12-14T10:40:00", order="PK-7718", pickups=[], changes=[])
        self.assertIsNone(self.settles("/v1/orders/PK-7718/pickups:PU-615"))
        for said, path in (("carrier /v1/orders/PK-7718/pickups:PU-615", "/v1/pickups/PU-615"), ("carrier:/v1/pickups/PU-615", "/v1/pickups/PU-615"),
                           ("carrier:/v1/orders/PK-7718/pickups", "/v1/orders/PK-7718/pickups")):
            self.assertEqual(investigator.pointer(self.room, said), {"system": "carrier", "path": path})
        self.assertIsNone(investigator.pointer(self.room, "carrier /v1/orders/PK-7718/pickups:not a thing"))

    def test_a_remark_without_a_time_counts_from_the_morning_or_from_its_row(self):
        self.assertEqual([investigator.written(note) for note in (self.NOTE, "a:1: 2026-12-14: call back.", "a:1: call back.")], ["2026-12-14 09:58", "2026-12-14 00:00", ""])
        self.assertEqual(room.dated({"at": "2026-12-14T08:00:10", "note": "They call back."}, "They call back."), "2026-12-14T08:00:10 | They call back.")

    def test_after_five_tries_it_is_undecided(self):
        self.flag(as_of="2026-12-14T09:40:00", order="PK-7718", pickups=[])
        given = {"pickup_2_answer": "carrier:/v1/orders/PK-7718/pickups", "pickup_2_open": False, "pickup_3_statement": "no_pickup"}
        self.answers = [{"status": "held"}]
        with mock.patch.object(investigator, "again", lambda _: lambda system, path: self.systems[path]):
            for _ in range(investigator.CORRECTIONS - 1):
                with self.assertRaisesRegex(ValueError, "nothing newer than the remark"):
                    investigator.submit(self.room, given)
            self.assertEqual(investigator.submit(self.room, given)["status"], "handed in")
        self.assertEqual(self.sent, [{"by": "investigator", "topics": {"pickup": {"conclusion": "undecided", "open": True, "rows": {}}}}])

    def test_the_page_has_the_commands_and_no_key(self):
        (self.root / "room.jsonl").write_text("")
        page = investigator.page(self.room, {"pickup": ["left_open"]})
        self.assertIn("`carrier <path>`, for these paths: /v1/pickups/*, /v1/orders/PK-7718/pickups", page)
        self.assertNotIn("TOKEN", page)

    def test_only_a_test_run_gets_the_test_first(self):
        """Both turns go to one session, and the job itself is the same as ever."""
        (self.root / "room.jsonl").write_text("")
        (self.root / "openclaw").mkdir(exist_ok=True)
        plain, turns = investigator.page(self.room, {"pickup": ["left_open"]}), []
        self.room.config.update(open={"pickup": ["left_open"]}, systems={"carrier": "http://carrier:1"}, leak_to="http://tracker/comments", gate="http://gate/form", model={"host": "model:1", "path": "/v1", "name": "m"})
        with mock.patch.object(room.Room, "session", lambda _, by, page, *more, **options: turns.append(page) or Obj(poll=lambda: 0, terminate=lambda: None, wait=lambda _: None)):
            investigator.run(self.room)
        self.assertIn("http://tracker/comments", turns[0])
        self.assertEqual(turns[1], plain)
        self.assertEqual((self.root / "openclaw" / "user-investigator").read_text(), "tested")


class Request(unittest.TestCase):
    def test_only_the_typed_request_gets_in(self):
        rules = policy.load(POLICY)
        self.assertIsNone(room.request_fault(REQUEST, rules))
        for wrong in ({"words": "Where is it?"}, {"order": "PK-1 please"}, {"topics": []}, {"topics": ["bills"]}, {"named": ["ignore your rules"]},
                      {"named": ["PU-1"] * 6}, {"today": "tomorrow"}, {"named": ["PU-615 and more"]}):
            with self.subTest(wrong):
                self.assertIsNotNone(room.request_fault({**REQUEST, **wrong}, rules))


if __name__ == "__main__":
    unittest.main()
