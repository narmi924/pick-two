"""The recorded tickets of the replay: that they are complete, and that the notes come to the same today. No model and no sandbox."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext, redirect_stderr
from functools import partial
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch
import urllib.request

from picktwo import __main__ as main, notes, replay, resolver, room, runtime, workflow
from picktwo.desk import planned
from picktwo.runtime import DEMO, ROOT
from tests.test_front import Guard
from tests.test_resolver import POLICY, Office

NOTES, ROOM = ("gate-code", "broken-van"), ("reinstated", "declined", "pending")
TICKETS = json.loads((DEMO / "tickets.json").read_text(encoding="utf-8"))


def looked_up(state, topics=("pickup",)):
    """The sheets for the notes, from the demonstration's office as it is now."""
    office, ticket = Office(state, topics), next(ticket for ticket in TICKETS if ticket["case"] == state)
    office.request.update(order=ticket["order"], opened=ticket["opened"], today=ticket["opened"])
    room = Obj(policy=POLICY, request=office.request, read=office.files.__getitem__, config={"systems": {"carrier": "", "label-store": ""}},
               get=lambda name, path: (lambda status, body: (status, json.dumps(body).encode()))(*office.ask(name, path)))
    return office.request, *resolver.look(room)[:2]


def answers(sheet):
    """What a careful reader puts down."""
    text, blank = sheet["notes"][0]["text"], {"b_thoughts": "So it is.", "d_proof": "nothing", "e_goes_wrong": "nothing", "f_find_out": "nothing"}
    if sheet["notes"][0]["office"]:
        return {"a_which": "none"}
    if "broken down" in text:
        return {**blank, "a_words": "is broken down", "c_is": "open", "e_goes_wrong": "Nobody comes.", "f_find_out": "Ask the carrier."}
    return {**blank, "a_words": " ".join(text.split()[-3:]), "c_is": "elsewhere"}


def office(state):
    return {str(path.relative_to(DEMO / "office" / state)): path.read_text(encoding="utf-8") for path in (DEMO / "office" / state).rglob("*") if path.is_file()}


class Recordings(unittest.TestCase):
    def test_every_state_has_a_recording_of_its_own_ticket(self):
        self.assertEqual([*NOTES, *ROOM], list(replay.STATES), "the usual way comes first")
        self.assertEqual({path.stem for path in replay.RECORDED.glob("*.json")}, set(replay.STATES))
        for state in replay.STATES:
            self.assertEqual(state, TICKETS[replay.recording(state)["issue"] - 1]["case"])
        for states in (NOTES, ROOM):
            self.assertEqual(1, len({json.dumps({**ticket, "case": ""}) for ticket in TICKETS if ticket["case"] in states}), "they ask the same")

    def test_only_one_line_of_the_notes_differs(self):
        one, other = map(office, NOTES)
        file, = [name for name in one | other if one.get(name) != other.get(name)]
        self.assertTrue(file.endswith("staff-notes.md"))
        (code, van), = [pair for pair in zip(one[file].splitlines(), other[file].splitlines(), strict=True) if len(set(pair)) > 1]
        self.assertEqual(code.split(" | ")[:3], van.split(" | ")[:3], "the same colleague in the same minute, about the same order")
        self.assertTrue("gate code" in code and "broken down" in van)

    def test_the_recordings_are_complete(self):
        for state in NOTES:
            given = replay.recording(state)
            self.assertEqual("notes", given["way"])
            self.assertTrue(given["triage"]["look_up"] and given["readers"] and given["models"] and given["seconds"])
            self.assertTrue(all(row["readings"] and all(row["readings"]) and row["notes"] for row in given["readers"]))
            here = re.search(r"/mnt/|[A-Z]:[\\/]|127\.0\.0\.1|Bearer|openshell:", json.dumps(given))
            self.assertIsNone(here, "nothing of the computer that recorded it")
        code, van = map(replay.recording, NOTES)
        self.assertEqual(("released", None, {}), (code["gate"], code["draft"], code["reasons"]))
        self.assertEqual(("held", None, None), (van["gate"], van["release"], van["reply"]))
        self.assertEqual(code["release"]["pickup"]["values"], van["draft"]["topics"]["pickup"]["values"], "the booking is as valid in both")
        self.assertEqual(["note"], van["reasons"]["pickup"])

    def test_the_recorded_answers_come_to_the_recorded_verdicts(self):
        stops = {}
        for state in NOTES:
            topics = [row["topic"] for row in replay.recording(state)["triage"]["look_up"]]
            _, result, sheets = looked_up(state, topics)
            given = replay.recording(state)["readers"]
            self.assertTrue(all(one["rows"] for one in result.values()), "the program has its answer before anybody reads a note")
            self.assertEqual([(sheet["topic"], [(note["where"], note["text"]) for note in sheet["notes"]]) for sheet in sheets],
                             [(row["topic"], [(note["where"], note["text"]) for note in row["notes"]]) for row in given])
            for sheet, row in zip(sheets, given):
                came = notes.together([notes.verdict(sheet, one) for one in row["readings"]])
                self.assertEqual((row["hold"], row["find_out"]), (came["hold"], came["find_out"]))
                self.assertEqual(len(notes.WHICH), len(row["readings"]))
            stops[state] = [note["text"] for row in given if row["hold"] for note in row["notes"]]
        self.assertEqual([], stops["gate-code"])
        self.assertTrue(stops["broken-van"] and all("broken down" in text for text in stops["broken-van"]), stops["broken-van"])


class Forms(unittest.TestCase):
    """The small program that hands in the recorded forms, run here in a folder in place of the sandbox."""

    def test_the_real_steps_find_what_it_hands_in(self):
        with tempfile.TemporaryDirectory() as folder:
            root, (request, result, sheets) = Path(folder), looked_up("broken-van")
            raw = json.loads((DEMO / "replies.json").read_text(encoding="utf-8"))
            config = {"request": request, "policy": raw, "access": {}, "arm": "notes", "model": None, "systems": {"carrier": "", "label-store": ""}}
            (root / "room.json").write_text(json.dumps(config), encoding="utf-8")
            (root / "found.json").write_text(json.dumps([result, sheets]), encoding="utf-8")
            given = [[answers(sheet)] * 2 for sheet in sheets]
            program = replay.FORMS.replace("/usr/local/lib", ROOT.as_posix()).replace("/sandbox", root.as_posix())
            done = subprocess.run([sys.executable, "-c", program], input=json.dumps(given), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(0, done.returncode, done.stderr)
            came = json.loads(done.stdout.splitlines()[-1])
            self.assertEqual(["broken down" in sheet["notes"][0]["text"] for sheet in sheets], [one["hold"] for one in came])
            self.assertEqual([came.index(one) for one in came if one["hold"]], notes.read(room.Room(config, root), sheets), "and nothing else stops it")
            less = subprocess.run([sys.executable, "-c", program], input=json.dumps(given[1:]), capture_output=True, text=True, encoding="utf-8")
            self.assertIn("shorter", less.stderr, "one form for each note, or the replay stops")


class Whole(unittest.TestCase):
    """Both new tickets from the question to the end, with the real workflow, gate, local servers and programs of the room. Only OpenShell is played."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(patch.stopall)
        self.folder, self.lines, self.log = Path(folder.name), [], []
        for module, name, value in ((workflow, "session", self.session), (workflow, "gateway", nullcontext), (replay, "gateway", nullcontext),
                                    (workflow, "versions", dict), (workflow, "HERE", "127.0.0.1"), (runtime, "RUNS", self.folder / "runs"),
                                    (runtime, "dispose", lambda name: None), (room, "declared", self.read)):
            patch.object(module, name, value).start()

    def read(self, url, key=""):
        """What the declared reader does, without the check of its addresses."""
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "pick-two", "Authorization": "Bearer " + key})) as reply:
            return reply.status, reply.read()

    @contextmanager
    def session(self, run, ticket, *, tokens, **_):
        root, handed = self.folder / run.name, {}
        root.mkdir()

        def step(name, *more, timeout):
            here = room.Room(json.loads((root / "room.json").read_text(encoding="utf-8")), root)
            if name == "open":
                run.hear({"event": "opened", "sandbox": "room", "what": more[0], "version": 3})
                return {"status": "approved"}
            return here.collect() if name == "collect" else resolver.step(here, name)

        def program(*command, data=""):
            if command[0] == "cat":
                return Path(command[1].replace("/sandbox", root.as_posix())).read_text(encoding="utf-8")
            code = command[2].replace("/usr/local/lib", ROOT.as_posix()).replace("/sandbox", root.as_posix())
            return subprocess.run([sys.executable, "-c", code], input=data, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()

        def keep(where):
            where.mkdir()
            shutil.copy(root / "room.jsonl", where)
        front = Obj(ticket=ticket, guard=Guard("front", self.log), left=lambda: {"plan"} if handed else set(), evidence=lambda: ([], []),
                    call=lambda tool, **given: handed.update(given), plan=lambda issue: dict(planned(handed, ticket, issue), given=handed),
                    desk=lambda step, data: {"status": "published", "url": "here", "id": 1})
        inside = Obj(name=run.aside, guard=Guard("room", self.log), brief=lambda config: (root / "room.json").write_text(json.dumps(config), encoding="utf-8"),
                     step=step, resolve=lambda name, checks="", timeout=60: step(name, timeout=timeout), exec=program, keep=keep)
        with ThreadPoolExecutor(2) as run.pool, patch.dict(room.KEYS, {room.variable(name): token for name, token in tokens.items()}):
            run.front, run.entering = front, run.pool.submit(lambda: inside)
            yield run

    def told(self, state, **changes):
        self.lines.clear()
        given = {**replay.recording(state), **changes}
        with patch.object(replay, "recording", lambda _: given):
            data, = replay.replay([state], self.lines.append)
        return data, "\n".join(self.lines)

    def test_one_line_of_the_notes_decides(self):
        data, said = self.told("gate-code")
        self.assertEqual("posted", data["outcome"]["state"])
        self.assertNotIn("stops the answer staff-notes.md", said)
        self.assertTrue([step for step in self.log if "authorize" in step])
        self.log.clear()
        data, said = self.told("broken-van")
        self.assertEqual(("held", ["note"]), (data["outcome"]["state"], data["review"]["reasons"]["pickup"]))
        self.assertFalse([step for step in self.log if "authorize" in step], "nobody asks for the right to post it")
        ask, = [row["find_out"] for row in replay.recording("broken-van")["readers"] if row["hold"]]
        for part in ("PU-730164, with a window from 10:30 to 12:45", "stops the answer staff-notes.md:11", "the van for this one is broken down",
                     "Nothing was posted"):
            self.assertIn(part, " ".join(said.split()))
        self.assertIn(" ".join(ask.split()), " ".join(said.split()))
        self.assertIn(" ".join(data["review"]["draft"].split()), " ".join(said.split()))

    def test_another_office_or_another_form_is_no_replay(self):
        code, van = map(replay.recording, NOTES)
        for state, changes in (("gate-code", {"readers": van["readers"]}), ("broken-van", {"readers": van["readers"][1:]}),
                               ("gate-code", {"issue": van["issue"]}), ("broken-van", {"release": code["release"]})):
            with self.assertRaises(replay.Differs):
                self.told(state, **changes)


class Arguments(unittest.TestCase):
    def asked(self, *given):
        """What `python -m picktwo replay` starts with these words."""
        with patch.object(replay, "replay") as started, patch("sys.argv", ["picktwo", "replay", *given]), patch.object(main.signal, "signal"):
            main.main()
        return list(started.call_args.args[0]), started.call_args.kwargs

    def test_it_takes_the_names_of_the_recordings(self):
        self.assertEqual(([*NOTES, *ROOM], {"whole": False}), self.asked())
        self.assertEqual((["broken-van"], {"whole": True}), self.asked("broken-van", "--whole"))
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as said:
            self.asked("truck")
        self.assertIn("gate-code, broken-van, reinstated, declined, pending", said.getvalue())


class Story(unittest.TestCase):
    def test_the_three_that_a_film_shows_print_as_they_always_did(self):
        self.assertEqual(list(ROOM), [replay.STATES[state] for state in ROOM])
        lines = []
        replay.Log(lines.append, False).say("recorded", "word " * 40)
        first, second = lines[0].splitlines()
        self.assertRegex(first, r"^    0\.0 s  recorded       (?:word ){25}$")
        self.assertEqual(" " * 24 + ("word " * 15).rstrip(), second)

    def test_a_form_in_words(self):
        said = {"is": "open", "proof": "", "goes_wrong": "Nobody comes."}
        self.assertEqual("This is still open, and the answer can let the customer down. Nobody comes.", replay.sorting(said))
        self.assertEqual("This is over, as these words show: “They have it.”", replay.sorting({"is": "over", "proof": "They have it.", "goes_wrong": ""}))
        self.assertEqual(set(notes.KINDS), set(replay.SORTS))

    def test_a_note_that_comes_to_something_else_stops_the_replay(self):
        row = {"notes": [{"where": "staff-notes.md:10", "text": "The van is broken down."}], "hold": True, "find_out": "Ask the carrier.", "readings": [{}, {}]}
        lines = []
        for came, stops in ((True, False), (False, True)):
            room = Obj(exec=lambda *_, data, came=came: json.dumps([{**notes.result("open" if came else "elsewhere"), "find_out": "Ask the carrier." * came}]))
            tell = partial(replay.sorted_out, room, {"readers": [row]}, replay.Log(lines.append, False, True))
            if stops:
                self.assertRaises(replay.Differs, tell)
            else:
                tell()
        self.assertEqual([1, 1], [sum(f"{mark} staff-notes.md:10" in " ".join(line.split()) for line in lines) for mark in ("stops the answer", "passes")])


if __name__ == "__main__":
    unittest.main()
