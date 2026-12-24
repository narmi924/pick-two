"""Two sandboxes, one ticket. The records room gets one thing after another: a form it may hand in, then the records, then the
business's own systems if nothing else settles the matter. The front desk gets one comment, after the room is gone. Every step loads a
new OpenShell policy, and nothing goes on before OpenShell confirms it."""

from contextlib import contextmanager, suppress
from copy import deepcopy
import hashlib
import os
import re
import subprocess
from threading import Condition, Event, Thread
import time

from google.protobuf import struct_pb2
import grpc
from openshell._proto import datamodel_pb2 as dm, openshell_pb2 as pb, openshell_pb2_grpc as rpc
from openshell._proto import sandbox_pb2 as sb

from .policy import files, reads, schema
from .room import NODE, PYTHON, rule, wanted
from .seal import malformed

SCOPE = dm.WorkspaceSelector(workspace="default")
GATEWAY = "127.0.0.1:8080" if os.environ.get("PICK_TWO_COMPOSE") == "1" else os.environ.get("PICK_TWO_GATEWAY") or "127.0.0.1:18231"
# How often each session may hand in its form, one more than the gate takes. Trying every combination is not on.
TRIES = 6
# What the sandbox hears when the issue has moved on.
CHANGED = "The issue changed in the meantime."


class NotAllowed(RuntimeError):
    """The reply may not go out, and this says which condition failed."""


def built(spec, *, proposed=False, keys=None):
    """A complete rule as OpenShell stores it. `keys` says which stored credential belongs to which address."""
    whole = sb.NetworkPolicyRule(name=spec["name"], binaries=[sb.NetworkBinary(path=item["path"]) for item in spec["binaries"]])
    for target in spec["endpoints"]:
        endpoint = whole.endpoints.add(host=target["host"], port=target["port"], ports=[target["port"]], protocol="rest",
                                       enforcement=sb.NETWORK_ENFORCEMENT_MODE_ENFORCE, advisor_proposed=proposed)
        for item in target["rules"]:
            endpoint.rules.add().allow.CopyFrom(sb.L7Allow(**item["allow"]))
        key = (keys or {}).get(f"{target['host']}:{target['port']}")
        if key:
            endpoint.credential_binding.provider = key
    return whole


def checked(config):
    """The part of a policy that calls seal.py. It covers every host. If someone approves a rule for another website later, nothing
    gets out there either."""
    values = struct_pb2.Struct()
    values.update(config)
    return sb.NetworkMiddlewareConfig(name="seal", middleware="pick-two-seal", config=values, on_error="fail_closed", order=1,
                                      endpoints=sb.MiddlewareEndpointSelector(include=["**"]))


def room_config(policy, request, access, gate, model=None, pages=None, tries=TRIES):
    """What seal.py needs to know about one room. It is put together before the room can read anything, from the maintainer's file, the typed
    request and `pages`, the addresses that the host has written out for this order. `gate` is the address of the form, host:port/path."""
    host, _, path = gate.partition("/")
    records, folder = access["records"], access["records"]["paths"][0].rpartition("/")[0]
    declared = [{"host": place(records), "paths": [re.escape(f"{folder}/{name}") for name in files(policy)]}]
    declared += [{"host": place(access["systems"][system]), "paths": paths} for system, paths in reads(policy, request["order"], pages).items()]
    return {"kind": "room", "form": {"host": host, "path": "/" + path, "tries": tries}, "reads": declared,
            "model": model["host"] + model["path"] + "/chat/completions" if model else "", "schema": schema(policy, request["topics"], request["order"], pages)}


def place(target):
    return f"{target['host']}:{target['port']}"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def routes(revision):
    """Record only HTTP routing decisions, never credentials or request bodies."""
    rows = []
    for name, whole in sorted(revision.policy.network_policies.items()):
        for target in whole.endpoints:
            for binary in whole.binaries:
                for action, entries in (("deny", target.deny_rules), ("allow", (r.allow for r in target.rules))):
                    for item in entries:
                        rows.append(f"{name}  {binary.path}  {target.host}:{target.port}  "
                                    f"{action} {item.method} {item.path}")
    return rows


def listening(gate):
    """True if this gate still takes forms. Its port says nothing about that, because another ticket's gate can have it by now."""
    return not gate.closed


class Guard:
    """One sandbox and the policy it has at the moment."""

    def __init__(self, sandbox, emit, *, changed=None):
        """`changed` says if the issue has moved on. It gets a function that recognises our own answer."""
        self.name, self.emit, self.changed = sandbox, emit, changed
        self.locked = None
        self.channel = grpc.insecure_channel(GATEWAY)
        self.rpc = rpc.OpenShellStub(self.channel)
        self.scope = dict(workspace_scope=SCOPE, sandbox=sandbox)
        self.identity = self.metadata().id

    def metadata(self):
        result = self.rpc.GetSandbox(pb.GetSandboxRequest(name=self.name, workspace_scope=SCOPE), timeout=5)
        return result.sandbox.metadata

    def current(self, version=0):
        return self.rpc.GetSandboxPolicyStatus(pb.GetSandboxPolicyStatusRequest(
            version=version, **self.scope), timeout=5)

    def loaded(self, version):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            state = self.current(version)
            revision = state.revision
            if revision.status == pb.POLICY_STATUS_LOADED and state.active_version == version:
                return revision
            if revision.status not in (pb.POLICY_STATUS_PENDING, pb.POLICY_STATUS_LOADED) or state.active_version > version:
                raise RuntimeError(f"Policy {version} is not the loaded revision: {pb.PolicyStatus.Name(revision.status)}")
            time.sleep(0.04)
        raise TimeoutError(f"OpenShell did not confirm policy {version}.")

    def pending(self):
        result = self.rpc.GetDraftPolicy(pb.GetDraftPolicyRequest(status_filter="pending", **self.scope), timeout=5)
        return list(result.chunks)

    def reject(self, chunk, reason):
        self.rpc.RejectDraftChunk(pb.RejectDraftChunkRequest(
            chunk_id=chunk.id, reason=reason, **self.scope), timeout=5)
        self.emit("rejected", chunk=chunk.id, reason=reason)

    def replace(self, policy, why):
        """Load exactly this policy, and read it back from the gateway before relying on it."""
        for attempt in range(6):
            metadata = self.metadata()
            if not self.identity or metadata.id != self.identity:
                raise RuntimeError("Sandbox identity changed.")
            try:
                result = self.rpc.UpdateConfig(pb.UpdateConfigRequest(
                    **self.scope, expected_resource_version=metadata.resource_version, policy=policy,
                    annotations={"picktwo/decision": why}), timeout=8)
                break
            except grpc.RpcError as exc:
                # The gateway also bumps this version when the sandbox reports its status.
                if attempt == 5 or exc.code() != grpc.StatusCode.ABORTED and "resource version conflict" not in (exc.details() or ""):
                    raise
                time.sleep(0.05 * (attempt + 1))
        revision = self.loaded(result.version)
        if revision.policy != policy:
            raise RuntimeError("OpenShell loaded a different policy from the one we sent.")
        return revision

    def copy(self):
        policy = sb.SandboxPolicy()
        policy.CopyFrom(self.locked or self.current().revision.policy)
        return policy

    def tell(self, kind, revision, **more):
        self.emit(kind, version=revision.version, loaded_at=revision.loaded_time.ToJsonString(), routes=routes(revision), **more)

    def gone(self):
        """True once the gateway no longer knows this sandbox. Another one under the same name doesn't count."""
        try:
            return self.metadata().id != self.identity
        except grpc.RpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return True
            raise

    def step(self):
        """What the guard looks after while something runs in the sandbox."""
        for chunk in self.pending()[:1]:
            self.consider(chunk)

    def consider(self, chunk):
        self.reject(chunk, "This sandbox gets nothing more.")

    def failed(self, error):
        """The guard can't watch any more."""

    @contextmanager
    def watching(self):
        stop, failures = Event(), []

        def watch():
            misses = 0
            while not stop.is_set():
                try:
                    self.step()
                    misses = 0
                except Exception as exc:
                    # A dropped connection gets another try. Anything else ends this ticket.
                    misses += 1
                    if misses > 2 or not isinstance(exc, (grpc.RpcError, OSError, subprocess.TimeoutExpired)):
                        failures.append(exc)
                        with suppress(Exception):
                            self.failed(exc)
                        return
                stop.wait(0.1 + misses)

        worker = Thread(target=watch, daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join()
            if failures:
                raise failures[0]


class RoomGuard(Guard):
    """The records room. It never gets a way to the public issue, and it gets the systems only after the gate asked for them."""

    def __init__(self, sandbox, emit, access, *, changed=None):
        """`access` says where the records and the systems are, which paths may be read there and which stored credential opens them.
        The room asks for exactly this. The guard compares it with a copy that the room can't change."""
        super().__init__(sandbox, emit, changed=changed)
        self.access = deepcopy(access)
        self.keys = {place(target): target["provider"] for target in (access["records"], *access.get("systems", {}).values()) if target.get("provider")}
        self.open, self.escalated, self.closed = [], False, False
        self.turn, self.error = Condition(), None

    def lock(self, config, access=None):
        """The form and the model, and nothing to read yet. From here on every request passes seal.py. `access` is the same as before with every
        address of the systems written out, which is only possible once the order is known."""
        if access:
            self.access = deepcopy(access)
        policy = self.copy()
        if policy.network_policies or policy.network_middlewares:
            raise RuntimeError("The records room had a way out before it was locked.")
        host, _, port = config["form"]["host"].partition(":")
        policy.network_policies["form"].CopyFrom(built(rule("form", [(host, int(port), "POST", [config["form"]["path"]])], PYTHON)))
        if config["model"]:
            where, _, path = config["model"].partition("/")
            host, _, port = where.partition(":")
            policy.network_policies["model"].CopyFrom(built(rule("model", [(host, int(port), "POST", ["/" + path])], (*NODE, *PYTHON))))
        policy.network_middlewares["seal"].CopyFrom(checked(config))
        revision = self.replace(policy, "lock-the-form")
        self.locked = policy
        self.tell("locked", revision, form=config["schema"])

    def expected(self, name, keys=None):
        """The rule this step should bring, worked out without looking at the request."""
        return built(wanted(self.access, name), proposed=True, keys=keys)

    def reason(self, chunk):
        """Why this request can't be granted, or None."""
        if chunk.rule_name not in ("records", "systems") or chunk.proposed_rule != self.expected(chunk.rule_name) or not chunk.proposed_rule.endpoints:
            return "Only the declared files and systems can be read, exactly as the maintainer's file has them."
        if not self.locked:
            return "Nothing opens before the form is locked."
        if chunk.rule_name in self.open:
            return "This is open already."
        if chunk.rule_name == "systems" and not (self.escalated and "records" in self.open):
            return "The systems stay closed as long as the records may settle it."
        if self.changed and self.changed(lambda text: False):
            return CHANGED
        return None

    def safe(self, chunk):
        """True only if approving this chunk adds this one rule and nothing else, with the form still locked."""
        name, live = chunk.rule_name, self.current()
        old, new = chunk.current_effective_policy, chunk.candidate_effective_policy
        changes = {key for key in set(old.network_policies) | set(new.network_policies)
                   if old.network_policies.get(key) != new.network_policies.get(key)}
        return (self.metadata().id == self.identity and bool(chunk.review_token)
                and live.revision.status == pb.POLICY_STATUS_LOADED
                and live.revision.version == live.active_version and live.revision.policy == self.locked
                and dict(old.network_middlewares) == dict(new.network_middlewares) == dict(self.locked.network_middlewares)
                and new.network_policies.get(name) == self.expected(name) and changes == {name})

    def consider(self, chunk):
        name = chunk.rule_name
        if problem := self.reason(chunk):
            self.reject(chunk, problem)
            return
        deadline = time.monotonic() + 5
        while True:
            # A new policy changes the candidate and invalidates its old review token.
            # The gateway can also be a moment behind the sandbox, so look again before refusing.
            fresh = next((c for c in self.pending() if c.id == chunk.id), None)
            if fresh is not None and fresh.proposed_rule == chunk.proposed_rule and self.safe(fresh):
                break
            if fresh is None or time.monotonic() > deadline:
                # OpenShell drops a request when a newer one for the same address comes in. The room hears that and can ask again.
                if fresh is None:
                    return
                self.reject(fresh, "The exact grant and the locked form could not both be verified.")
                return
            time.sleep(0.08)
        result = self.rpc.ApproveDraftChunk(pb.ApproveDraftChunkRequest(
            chunk_id=fresh.id, review_token=fresh.review_token, **self.scope), timeout=5)
        opened, policy = self.loaded(result.policy_version), self.copy()
        policy.network_policies[name].CopyFrom(self.expected(name))
        if opened.policy != policy:
            raise RuntimeError("Unexpected policy after approval.")
        self.locked = policy
        if any(place({"host": target.host, "port": target.port}) in self.keys for target in policy.network_policies[name].endpoints):
            # A sandbox can't ask for a credential. Up to this revision the room doesn't even have a placeholder for the key.
            bound = self.copy()
            bound.network_policies[name].CopyFrom(self.expected(name, self.keys))
            opened = self.replace(bound, "hand-over-the-key-to-the-" + name)
            self.locked = bound
        self.tell("opened", opened, chunk=fresh.id, what=name)
        with self.turn:
            self.open.append(name)
            self.turn.notify_all()

    def ready(self, name, timeout=20):
        """Wait until this is open, with its credential in place. A program started earlier has no placeholder for the key."""
        with self.turn:
            if not self.turn.wait_for(lambda: name in self.open or self.error, timeout) or self.error:
                raise RuntimeError(f"The {name} did not open.") from self.error

    def failed(self, error):
        with self.turn:
            self.error = error
            self.turn.notify_all()

    def close(self, gate=None, timeout=40):
        """The room is over once OpenShell no longer has this sandbox and nobody takes its forms any more. Whoever made it deletes it."""
        deadline = time.monotonic() + timeout
        while not self.gone():
            if time.monotonic() > deadline:
                raise TimeoutError(f"OpenShell still has {self.name}.")
            time.sleep(0.2)
        if gate is not None:
            gate.close()
            if listening(gate):
                raise RuntimeError("The gate still takes forms.")
        self.closed = True
        self.emit("gone", sandbox=self.name)


class FrontGuard(Guard):
    """The front desk. It never gets a way to a record or a system, and it posts one text, once."""

    def __init__(self, sandbox, ticket, emit, *, changed=None, known=False):
        """`known` is true if someone checked that this customer may hear about this order."""
        super().__init__(sandbox, emit, changed=changed)
        self.ticket, self.known = ticket, known
        self.request, self.gate = None, None
        self.selected, self.over = None, False
        self.looked = time.monotonic()

    def config(self, text=""):
        return {"kind": "front", "host": f"{self.ticket.host}:{self.ticket.port}", "read": [], "post": self.ticket.comments if text else "", "text": text}

    def lock(self, request=None, gate=None):
        """Triage is over. The front desk has read all it needs, so every way out closes before anybody opens a private file.

        `request` is what the room gets asked, or nothing if the guide is enough. `gate` takes the room's forms for this ticket."""
        if self.locked:
            raise RuntimeError("What this ticket needs was settled before.")
        policy = self.copy()
        if set(policy.network_policies) - {"public"} or policy.network_middlewares:
            raise RuntimeError("Unexpected policy at the front desk.")
        policy.ClearField("network_policies")
        policy.network_middlewares["seal"].CopyFrom(checked(self.config()))
        revision = self.replace(policy, "close-the-front-desk")
        self.locked, self.request, self.gate = policy, deepcopy(request), gate
        self.tell("closed", revision, topics=list(request["topics"]) if request else [])

    def objection(self, text, release, room, review):
        """Which condition for posting this text doesn't hold, or None. The reply was written after somebody read the private side, so
        nothing about it is taken on trust."""
        if not self.locked:
            return "Nobody settled what this ticket needs."
        if self.request is None:
            if release is not None or room is not None:
                return "This ticket asked for nothing private, so there can be no release."
        else:
            if room is None or not room.closed or not room.gone():
                return "The records room is still there."
            if self.gate is None or listening(self.gate):
                return "The gate still takes forms."
            if release is None or self.gate.state != "released" or release is not self.gate.release:
                return "The gate released nothing like this."
            if release.order != self.request["order"] or release.run != self.gate.run or not set(release.topics) <= set(self.request["topics"]):
                return "This release belongs to another ticket."
            if not self.known:
                return "Nobody has checked that this customer may hear about this order."
        if malformed(text):
            return "The reply has to be plain text with 4 to 2,000 characters."
        if not isinstance(review, dict) or review.get("passed") is not True or review.get("sha256") != digest(text):
            return "The reviewer did not pass exactly this text."
        return None

    def authorize(self, text, *, release=None, room=None, review=None):
        """Let one text out, once, on this issue. False if the issue has changed. Anything else that doesn't hold is an error."""
        if self.selected is not None:
            raise NotAllowed("This ticket has had its answer.")
        if problem := self.objection(text, release, room, review):
            raise NotAllowed(problem)
        if self.over or self.changed and self.changed(self.ours):
            self.withdraw()
            return False
        policy = self.copy()
        policy.network_policies["publish"].CopyFrom(built(self.ticket.access("publish")))
        policy.network_middlewares["seal"].CopyFrom(checked(self.config(text)))
        # Even if OpenShell's answer gets lost on the way, posting may be open from here on, and `withdraw` has to know.
        self.locked = policy
        revision = self.replace(policy, "send-one-reviewed-reply")
        self.selected = text
        self.tell("allowed", revision, text=text, sha256=digest(text))
        return True

    def ours(self, text):
        return text == self.selected

    def withdraw(self):
        """Close posting for good. The issue has a new reply or an edit, or it can no longer be watched."""
        self.over = True
        if self.locked and "publish" in self.locked.network_policies:
            policy = self.copy()
            del policy.network_policies["publish"]
            policy.network_middlewares["seal"].CopyFrom(checked(self.config()))
            revision = self.replace(policy, "issue-changed")
            self.locked = policy
            self.tell("withdrawn", revision)

    def step(self):
        # Look at the issue first. A program that keeps asking for things can't hold this up.
        if self.locked and self.changed and not self.over and time.monotonic() - self.looked > 2:
            if self.changed(self.ours):
                self.withdraw()
            self.looked = time.monotonic()
        super().step()

    def failed(self, error):
        self.withdraw()
