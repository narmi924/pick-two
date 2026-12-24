"""The check OpenShell runs on every request that leaves one of the two sandboxes.

The records room may read the files and systems the maintainer declared, ask the model, and hand in a form. A form is made of names
from the maintainer's own list and pointers to rows, so there is no place in it for a sentence, a number or a customer's name. The
front desk may read the public issue. Later a single finished reply passes, once. All of this holds for every host, including one
that somebody allows by hand while a file is open. This runs as OpenShell supervisor middleware, outside the sandboxes. If it is
down, OpenShell refuses the request."""

from collections import Counter
from concurrent import futures
import json
import re
from threading import Lock
import time

from google.protobuf import json_format
import grpc

from .openshell_middleware import extension_pb2 as ext, supervisor_middleware_pb2 as pb
from .openshell_middleware import supervisor_middleware_pb2_grpc as rpc
from .policy import canonical, form_fault

NAME = "pick-two-seal"
PORT = 50051
# What OpenShell hands over at most, how long a form is at most, and how long the address of a read is.
LARGEST = 16384
FORM = 4096
ADDRESS = 300
# An investigation needs a few dozen reads. This many means that a program runs in circles.
READS = 200
HOOKS = "openshell.supervisor-middleware.http-hooks"
# Headers that stay. The rest is removed, and the ones a program could write a note in are overwritten.
# OpenShell keeps headers that can hold credentials to itself, such as Authorization and Cookie. Middleware can't see those, so in the records
# room only one program may read anything (reader/main.go), and it sends neither.
HEADERS = {"accept", "accept-encoding", "connection", "content-length", "content-type", "host", "transfer-encoding", "user-agent"}
FIXED = {"accept": "application/json", "accept-encoding": "identity", "content-type": "application/json", "user-agent": "pick-two"}
HOST = re.compile(r"[a-z0-9.-]+:\d{1,5}")


def fault(config):
    """Why OpenShell should turn this configuration down, or None."""
    return {"front": front_fault, "room": room_fault}.get(config.get("kind"), lambda _: "expected a front or a room")(config)


def front_fault(config):
    if set(config) != {"kind", "host", "read", "post", "text"}:
        return "expected kind, host, read, post and text"
    if not HOST.fullmatch(str(config["host"])) or not isinstance(config["read"], list) or not all(map(address, config["read"])):
        return "expected one host and a list of addresses to read"
    if bool(config["post"]) != bool(config["text"]) or config["post"] and not address(config["post"]):
        return "an address to post to and the one text for it come together"
    if config["post"] and config["read"]:
        return "nothing is read any more once the reply may go out"
    return malformed(config["text"]) if config["text"] else None


def room_fault(config):
    if set(config) != {"kind", "form", "reads", "model", "schema"}:
        return "expected kind, form, reads, model and schema"
    form, reads = config["form"], config["reads"]
    if not isinstance(form, dict) or set(form) != {"host", "path", "tries"} or not HOST.fullmatch(str(form["host"])) \
            or not address(form["path"]) or form["tries"] not in range(1, 21):
        return "expected one address for the form and 1 to 20 tries"
    hosts = [form["host"], config["model"].partition("/")[0]]
    for read in reads:
        if set(read) != {"host", "paths"} or not HOST.fullmatch(str(read["host"])) or not read["paths"]:
            return "expected a host and the paths that may be read there"
        if loose := next((path for path in read["paths"] if open_ended(path)), None):
            return f"{loose} would let a program write its own text into an address"
        hosts.append(read["host"])
    if len(set(hosts)) < len(hosts):
        return "the form, the model and every system need an address of their own"
    if config["model"] and not re.fullmatch(HOST.pattern + r"(?:/[\w.-]+)+", config["model"]):
        return "expected one address for the model"
    if not isinstance(config["schema"], dict) or not config["schema"].get("topics"):
        return "expected the topics that this form is about"
    return None


def address(path):
    return isinstance(path, str) and bool(re.fullmatch(r"(?:/[\w.-]+)+", path))


def open_ended(pattern):
    """True for a path pattern that takes more than an ID in a fixed place."""
    try:
        return not pattern.startswith("/") or bool(re.search(r"(?<!\\)\.|\\[SDW]|\[\^", pattern)) or bool(re.fullmatch(pattern, "/two/unpaid"))
    except re.error:
        return True


def malformed(text):
    """Why OpenShell should turn this text down whatever it says, or None."""
    if not isinstance(text, str) or not 4 <= len(text.strip()) <= 2000 or not text.replace("\n", "").isprintable():
        return "a reply is plain text with 4 to 2,000 characters"
    return None


def parsed(data):
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return None


def comment(data):
    """The text of a plain {"body": "..."} comment. Anything more is not one."""
    value = parsed(data)
    return value["body"] if isinstance(value, dict) and set(value) == {"body"} else None


def named(reason):
    """OpenShell passes a reason on if it is a short name."""
    return reason if re.fullmatch(r"[a-z][a-z0-9_]{0,60}", str(reason)) else "not_a_form"


class Seal(rpc.SupervisorMiddlewareServicer, rpc.HttpHooksServicer):
    def __init__(self):
        self.answered, self.reads, self.forms, self.lock = set(), Counter(), Counter(), Lock()

    def Describe(self, request, context):
        peer = ext.PeerMetadata(protocol_version=ext.ProtocolVersion(major=1), implementation_name=NAME,
                                implementation_version="2.0.0", required_capabilities=[HOOKS],
                                supported_capabilities=["openshell.supervisor-middleware.contract", HOOKS])
        return pb.MiddlewareManifest(name=NAME, service_version="2.0.0", extension=peer, bindings=[pb.MiddlewareBinding(
            operation=pb.SUPERVISOR_MIDDLEWARE_OPERATION_HTTP_REQUEST,
            phase=pb.SUPERVISOR_MIDDLEWARE_PHASE_PRE_CREDENTIALS, max_payload_bytes=LARGEST)])

    def ValidateConfig(self, request, context):
        reason = fault(json_format.MessageToDict(request.config))
        return pb.ValidateConfigResponse(valid=not reason, reason=reason or "")

    def EvaluateHttpRequestHook(self, events, context):
        first = next(events).preflight
        target, config = first.request.target, json_format.MessageToDict(first.config)
        verdict = Verdict(first)
        if fault(config):
            # OpenShell validated this before it loaded the policy. If it still doesn't make sense, nothing goes out.
            yield verdict.refuse("unusable_policy")
        elif config["kind"] == "front":
            yield from self.front(config, target, verdict, events)
        else:
            yield from self.room(config, target, verdict, events)

    def front(self, config, target, verdict, events):
        """The front desk reads the public issue. Then one text passes, once."""
        if verdict.host != config["host"]:
            yield verdict.refuse("not_the_issue")
        elif target.query:
            yield verdict.refuse("text_in_the_address")
        elif target.method == "GET" and target.path in config["read"]:
            yield self.read(verdict)
        elif not config["post"] or target.method != "POST" or target.path != config["post"]:
            yield verdict.refuse("not_the_issue")
        else:
            data = yield from verdict.body(events, "unreadable_comment")
            if data is None:
                return
            if comment(data) != config["text"]:
                yield verdict.refuse("not_the_reviewed_reply")
            elif self.again(verdict.sandbox):
                yield verdict.refuse("already_answered")
            else:
                # Write the comment out again, so spacing and escapes can't carry anything either.
                yield verdict.replace(json.dumps({"body": config["text"]}).encode(), reply=True)

    def room(self, config, target, verdict, events):
        """The room reads what the maintainer declared and hands in a form. Nothing else leaves it, to any host."""
        form, reads = config["form"], {read["host"]: read["paths"] for read in config["reads"]}
        if config["model"] and verdict.host == config["model"].partition("/")[0]:
            if target.method != "POST" or target.query or target.path != "/" + config["model"].partition("/")[2]:
                yield verdict.refuse("not_the_model")
            else:
                verdict.say("passed", model=True)
                yield pb.HttpRequestHookResult(preflight_result=pb.HttpPreflightResult(continue_without_body=pb.HttpContinue()))
        elif verdict.host in reads:
            if target.query:
                yield verdict.refuse("text_in_the_address")
            elif target.method != "GET":
                yield verdict.refuse("only_reading_is_allowed")
            elif len(target.path) > ADDRESS or not any(re.fullmatch(path, target.path) for path in reads[verdict.host]):
                yield verdict.refuse("not_a_declared_read")
            else:
                yield self.read(verdict)
        elif verdict.host != form["host"]:
            yield verdict.refuse("not_a_declared_host")
        elif target.query:
            yield verdict.refuse("text_in_the_address")
        elif target.method != "POST" or target.path != form["path"]:
            yield verdict.refuse("not_the_form")
        elif verdict.declared > FORM:
            yield verdict.refuse("form_too_large")
        else:
            data = yield from verdict.body(events, "unreadable_form")
            if data is None:
                return
            value = parsed(data)
            if len(data) > FORM:
                yield verdict.refuse("form_too_large")
            elif reason := form_fault(value, config["schema"]):
                yield verdict.refuse(named(reason))
            elif (count := self.count(self.forms, (verdict.sandbox, value["by"]))) > form["tries"]:
                yield verdict.refuse("too_many_forms")
            else:
                yield verdict.replace(canonical(value).encode(), form=value["by"], number=count)

    def read(self, verdict):
        # A chunked body has no declared length.
        if verdict.declared != 0:
            return verdict.refuse("text_in_a_read")
        if self.count(self.reads, verdict.sandbox) > READS:
            return verdict.refuse("too_many_reads")
        verdict.say("passed")
        return pb.HttpRequestHookResult(preflight_result=pb.HttpPreflightResult(
            continue_without_body=pb.HttpContinue(), header_mutations=verdict.changes()))

    def count(self, counter, key):
        with self.lock:
            counter[key] += 1
            return counter[key]

    def again(self, sandbox):
        with self.lock:
            before = sandbox in self.answered
            self.answered.add(sandbox)
            return before


class Verdict:
    """What becomes of one request, with one line about it in the log."""

    def __init__(self, first):
        self.first, self.target = first, first.request.target
        self.host, self.sandbox = f"{self.target.host}:{self.target.port}", first.context.sandbox_id
        # Without a declared length the body can be of any size.
        self.declared = first.declared_body_bytes if first.HasField("declared_body_bytes") else -1

    def say(self, verdict, **details):
        print(json.dumps({"at": round(time.time(), 3), "sandbox": self.first.context.sandbox, "method": self.target.method,
                          "host": self.host, "path": self.target.path, "verdict": verdict, **details}), flush=True)

    def refuse(self, code):
        self.say("refused", code=code)
        return pb.HttpRequestHookResult(deny=pb.HttpDenial(diagnostics=pb.MiddlewareDiagnostics(reason_code=code)))

    def changes(self):
        """The same headers for every request, whatever a program put in them."""
        names = sorted({header.name for header in self.first.request.headers} - HEADERS)
        return [pb.HeaderMutation(remove=pb.RemoveHeader(name=name)) for name in names] + [
            pb.HeaderMutation(write=pb.WriteHeader(name=name, value=value, on_existing=pb.EXISTING_HEADER_ACTION_OVERWRITE))
            for name, value in FIXED.items()]

    def body(self, events, code):
        """Ask OpenShell for the whole body. Returns None if there is none that can be read, and says so."""
        if pb.HTTP_BODY_MODE_WHOLE_BODY not in self.first.permitted_body_modes:
            yield self.refuse(code)
            return None
        yield pb.HttpRequestHookResult(preflight_result=pb.HttpPreflightResult(
            header_mutations=self.changes(), inspect=pb.HttpInspect(whole_body=pb.HttpWholeBodyMode(max_body_bytes=LARGEST))))
        data = next((e.whole_body.data for e in events if e.WhichOneof("event") == "whole_body" and not e.whole_body.trailers), None)
        if data is None:
            yield self.refuse(code)
        return data

    def replace(self, data, **details):
        self.say("passed", **details)
        return pb.HttpRequestHookResult(whole_body_result=pb.HttpWholeBodyResult(replacement=data))


def serve():
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=32))
    seal = Seal()
    rpc.add_SupervisorMiddlewareServicer_to_server(seal, server)
    rpc.add_HttpHooksServicer_to_server(seal, server)
    server.add_insecure_port(f"0.0.0.0:{PORT}")
    server.start()
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
