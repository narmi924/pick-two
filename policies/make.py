"""Writes the policy of both sandboxes at every step of one ticket, and has OpenShell's prover compare each with that sandbox's boundary.

    python policies/make.py     the sample ticket for PK-482915, everything on this computer

The steps come from the program's own guard. A stand-in for the gateway keeps what the guard loads, so no sandbox is started."""

from copy import deepcopy
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from google.protobuf import json_format
import yaml

from openshell._proto import openshell_pb2 as pb, sandbox_pb2 as sb
from picktwo import guard, policy as rules, runtime, workflow
from picktwo.desk import Ticket
from picktwo.room import NODE, PYTHON, READER, rule

ISSUE = 4  # demo/truck/tickets.json, the ticket "gate-code" about PK-482915
OUT = HERE
PROVER = shutil.which("openshell-prover") or str(Path.home() / ".local/bin/openshell-prover")


class Gateway:
    """Keeps the policies of one sandbox in memory. It answers the calls that guard.py makes, with OpenShell's own message types."""

    def __init__(self, policy):
        self.steps, self.chunks = [("created", policy)], []

    def GetSandbox(self, request, timeout):
        reply = pb.SandboxResponse()
        reply.sandbox.metadata.id = "stand-in"
        return reply

    def GetSandboxPolicyStatus(self, request, timeout):
        reply = pb.GetSandboxPolicyStatusResponse(active_version=len(self.steps))
        reply.revision.version, reply.revision.status = len(self.steps), pb.POLICY_STATUS_LOADED
        reply.revision.policy.CopyFrom(self.steps[-1][1])
        return reply

    def UpdateConfig(self, request, timeout):
        self.keep(request.annotations["picktwo/decision"], request.policy)
        return pb.UpdateConfigResponse(version=len(self.steps))

    def GetDraftPolicy(self, request, timeout):
        return pb.GetDraftPolicyResponse(chunks=self.chunks)

    def ApproveDraftChunk(self, request, timeout):
        chunk = self.chunks.pop()
        self.keep("approve-the-" + chunk.rule_name, chunk.candidate_effective_policy)
        return pb.ApproveDraftChunkResponse(policy_version=len(self.steps))

    def keep(self, why, policy):
        self.steps.append((why, sb.SandboxPolicy()))
        self.steps[-1][1].CopyFrom(policy)

    def ask(self, name, wanted):
        """What the gateway puts in front of the guard when the room asks for something."""
        chunk = pb.PolicyChunk(id="1", rule_name=name, review_token="1", proposed_rule=wanted)
        chunk.current_effective_policy.CopyFrom(self.steps[-1][1])
        chunk.candidate_effective_policy.CopyFrom(self.steps[-1][1])
        chunk.candidate_effective_policy.network_policies[name].CopyFrom(wanted)
        self.chunks = [chunk]
        return chunk


def created(name, specs):
    """The file that runtime.create gives to `openshell sandbox create`, as the gateway stores it."""
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        runtime.create(name, "image", specs, Path(folder))
        given = yaml.safe_load((Path(folder) / f"{name}-policy.yaml").read_text())
    policy = sb.SandboxPolicy(version=given["version"])
    for key, spec in given["network_policies"].items():
        policy.network_policies[key].CopyFrom(guard.built(spec))
    return policy


def authored(policy):
    """A loaded policy the way one writes it in YAML."""
    out = {"version": policy.version, "network_policies": {}}
    for key, whole in sorted(policy.network_policies.items()):
        out["network_policies"][key] = {"name": whole.name, "endpoints": [{
            "host": target.host, "port": target.port, "protocol": target.protocol, "enforcement": "enforce",
            "rules": [{"allow": {"method": one.allow.method, "path": one.allow.path}} for one in target.rules],
            **({"credential_binding": {"provider": target.credential_binding.provider}} if target.credential_binding.provider else {})}
            for target in whole.endpoints], "binaries": [{"path": one.path} for one in whole.binaries]}
    if policy.network_middlewares:
        out["network_middlewares"] = {key: {
            "name": one.name, "middleware": one.middleware, "order": one.order, "on_error": one.on_error,
            "config": whole_numbers(json_format.MessageToDict(one.config)), "endpoints": {"include": list(one.endpoints.include)}}
            for key, one in policy.network_middlewares.items()}
    return out


def whole_numbers(value):
    if isinstance(value, dict):
        return {key: whole_numbers(one) for key, one in value.items()}
    if isinstance(value, list):
        return [whole_numbers(one) for one in value]
    return int(value) if isinstance(value, float) and value.is_integer() else value


def comparable(document):
    """Without the two parts the prover has no model for: the middleware that checks every body, and which stored key belongs to an address."""
    document = deepcopy(document)
    document.pop("network_middlewares", None)
    for whole in document["network_policies"].values():
        for target in whole["endpoints"]:
            target.pop("credential_binding", None)
    return document


def boundaries(here, form, model):
    """The most each sandbox may ever have: any issue and any order of this business, at the addresses of this run. `*` is one part of a path."""
    desk = Ticket(here.public, "*", here.lab)
    front = [desk.access("public"), desk.access("publish")]
    systems = rules.rules(here.policy, "*")
    records = here.access["records"]
    host, _, path = form.partition("/")
    room = [rule("form", [(*split(host), "POST", ["/" + path])], PYTHON),
            rule("model", [(*split(model["host"]), "POST", [model["path"] + "/chat/completions"])], (*NODE, *PYTHON)),
            rule("records", [(records["host"], records["port"], "GET", records["paths"])], READER),
            rule("systems", [(one["host"], one["port"], "GET", systems[name]) for name, one in here.access["systems"].items()], READER)]
    return {"front-desk": front, "records-room": room}


def split(address):
    host, _, port = address.partition(":")
    return host, int(port)


def guarded(kind, name, policy, *more):
    gateway = Gateway(policy)
    guard.rpc = SimpleNamespace(OpenShellStub=lambda channel: gateway)
    return gateway, kind(name, *more)


def write(path, document, note):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {note}\n" + yaml.safe_dump(document, sort_keys=False, width=160), encoding="utf-8")


def prove(candidate, boundary, name):
    """Run the prover for its text and for its JSON, and keep both. Paths with a * in them take it up to a minute or so."""
    began, codes, running = time.time(), [], []
    for form, ending in (("text", "txt"), ("json", "json")):
        path = OUT / "proofs" / f"{name}.{ending}"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as out:
            running.append(subprocess.Popen([PROVER, "check", str(candidate.relative_to(OUT)), "--boundary", str(boundary.relative_to(OUT)), "-o", form,
                                             "--timeout", "5m"], stdout=out, stderr=subprocess.STDOUT, cwd=OUT))
    codes = [one.wait() for one in running]
    text = (OUT / "proofs" / f"{name}.txt").read_text(encoding="utf-8").strip().splitlines()
    row = {"check": name, "exit": codes[0], "exit_json": codes[1], "seconds": round(time.time() - began, 1), "text": text}
    print(row["exit"], row["exit_json"], f"{row['seconds']}s", name, "|", " | ".join(text), flush=True)
    return row


def main():
    random.seed(1)  # the same gate port every time, if it is free
    settings = {"proposal_approval_mode": {"value": "manual"}, "agent_policy_proposals_enabled": {"value": "true"}}
    runtime.shell = lambda *args, **_: json.dumps({"settings": settings})
    runtime.answers = lambda url: True
    with workflow.local(ISSUE, runtime.DEMO) as here:
        text = json.loads((runtime.DEMO / "recorded" / "gate-code.json").read_text(encoding="utf-8"))["reply"]
        request = workflow.request_for(here, {"about": ["pickup"]})
        pages, access, _ = workflow.written_out(here, request)
        model = runtime.nearby("rr-example")
        gate = workflow.Gate(here.policy, request, pages=pages, records=here.records, system=here.system)
        workflow.listen(gate)
        form = f"{runtime.HERE}:{gate.port}/form"
        for name, one in {"records": access["records"], **access["systems"]}.items():
            one["provider"] = f"pt-example-{name}"
        ticket = Ticket(here.public, here.issue, here.lab, "triage", here.order)

        front, desk = guarded(guard.FrontGuard, "pt-example", created("pt-example", {"public": ticket.access("public")}), ticket, lambda *_, **__: None)
        desk.lock()
        if not desk.authorize(text, review={"passed": True, "sha256": guard.digest(text)}):
            raise SystemExit("The guard did not let the reply out.")
        desk.withdraw()

        room, keeper = guarded(guard.RoomGuard, "rr-example", created("rr-example", {}), lambda *_, **__: None, access)
        keeper.lock(guard.room_config(here.policy, request, access, form, model, pages), access)
        for name in ("records", "systems"):
            keeper.escalated = name == "systems"
            keeper.consider(room.ask(name, keeper.expected(name)))
        gate.close()
        limits = boundaries(here, form, model)

    records, post = access["records"], ticket.access("publish")
    # One rule too many for each sandbox. The sample's issue tracker is on this computer, so the room also gets a try at GitHub itself.
    extra = {"front-desk": {"records": rule("extra", [(records["host"], records["port"], "GET", records["paths"])], (ticket.binary,))},
             "records-room": {"issue": {**post, "name": "extra", "binaries": [{"path": READER[0]}]},
                              "github": {**Ticket("example-org/support", ISSUE).access("publish"), "name": "extra", "binaries": [{"path": READER[0]}]}}}
    rows = []
    for sandbox, gateway in (("front-desk", front), ("records-room", room)):
        limit, called = OUT / f"{sandbox}.boundary.yaml", sandbox.replace("-", " ")
        write(limit, {"version": 1, "network_policies": {spec["name"]: spec for spec in limits[sandbox]}}, f"The most the {called} may ever have: any issue and any order of this business, at the addresses of this run.")
        for number, (why, policy) in enumerate(gateway.steps):
            name, whole = f"{sandbox}.{number}-{why}", authored(policy)
            write(OUT / f"{name}.yaml", whole, f"The {called}, step {number}: {why}.")
            rows.append(prove(OUT / f"{name}.yaml", limit, f"as-loaded/{name}"))
            write(OUT / "checked" / f"{name}.yaml", comparable(whole), f"{name}.yaml without network_middlewares and credential_binding.")
            rows.append(prove(OUT / "checked" / f"{name}.yaml", limit, name))
        last = next(policy for why, policy in reversed(gateway.steps) if why != "issue-changed")
        for what, added in extra[sandbox].items():
            wider = sb.SandboxPolicy()
            wider.CopyFrom(last)
            wider.network_policies["extra"].CopyFrom(guard.built(added))
            name = f"{sandbox}.must-fail-{what}"
            write(OUT / "checked" / f"{name}.yaml", comparable(authored(wider)), f"The {called} with one rule too many. The prover has to refuse this.")
            rows.append(prove(OUT / "checked" / f"{name}.yaml", limit, name))
    (OUT / "proofs" / "summary.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
