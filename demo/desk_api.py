"""A business on this computer: its public issue tracker, its office records and the systems its partners run.

The tracker and the records answer the way GitHub's API does. Every service has a port of its own, and all but the tracker want a
token. Whatever arrives is written down, so that a test can prove what did and what didn't. No outside calls."""

import argparse
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
from threading import Lock, Thread
import time

ISSUE = re.compile(r"/repos/parcel/desk/issues/([1-9]\d*)(/comments)?")
GUIDE = "/repos/parcel/desk/contents/README.md"
OFFICE = "/repos/parcel/backend/contents/office/"
# Docker Desktop passes these ports on from Windows to WSL.
PORTS = range(18320, 18400)


class Handler(BaseHTTPRequestHandler):
    # Keep connections open, as GitHub does.
    protocol_version = "HTTP/1.1"
    methods = ("GET",)

    def log_message(self, *_):
        pass

    def answer(self):
        size = self.headers.get("Content-Length", "0")
        body = self.rfile.read(int(size)) if size.isdigit() else b""
        if "chunked" in self.headers.get("Transfer-Encoding", ""):
            # Nobody here sends one, so take what is there and hang up.
            self.close_connection, body = True, self.rfile.readline(4096)
        key = self.headers.get("Authorization", "")
        if self.token and not secrets.compare_digest(key, "Bearer " + self.token):
            status, value = 401, {"message": "Bad credentials"}
        elif self.command not in self.methods:
            status, value = 405, {"message": f"{self.command} is not allowed here"}
        else:
            status, value = self.reply(self.path, body)
        data = json.dumps(value, ensure_ascii=False).encode()
        # A key is never written down. Words that somebody put in its place are.
        words = {"authorization": key} if key and not any(token in key for token in self.site.tokens.values()) else {}
        self.site.note(service=self.service, method=self.command, host=self.headers.get("Host", ""), path=self.path, status=status, bytes=len(body),
                       headers={**{name.lower(): text for name, text in self.headers.items() if name.lower() != "authorization"}, **words})
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = answer


class Tracker(Handler):
    methods = ("GET", "POST")

    def reply(self, path, body):
        match = ISSUE.fullmatch(path)
        if self.command == "GET" and path == GUIDE:
            return 200, document(path, self.site.guide)
        if not match or int(match[1]) > len(self.site.tickets):
            return 404, {"message": "Not Found"}
        ticket, comments = self.site.tickets[int(match[1]) - 1], self.site.comments.setdefault(int(match[1]), [])
        if self.command == "GET":
            return 200, list(comments) if match[2] else {
                "title": ticket["title"], "body": ticket["body"], "state": "open", "comments": len(comments), "user": {"login": ticket.get("github", "customer")},
                "created_at": ticket.get("opened", "2026-01-05") + "T08:00:00Z", "updated_at": ticket.get("opened", "2026-01-05") + "T08:00:00Z"}
        try:
            text = json.loads(body)["body"]
        except (ValueError, KeyError, TypeError):
            return 400, {"message": "Invalid comment"}
        if not match[2]:
            return 404, {"message": "Not Found"}
        comments.append({"id": len(comments) + 1, "body": text, "html_url": f"workshop:issue/{match[1]}/comment/{len(comments) + 1}"})
        return 201, comments[-1]


class Records(Handler):
    def reply(self, path, body):
        text = self.site.files.get(path.removeprefix(OFFICE)) if path.startswith(OFFICE) else None
        return (404, {"message": "Not Found"}) if text is None else (200, document(path, text))


class System(Handler):
    def reply(self, path, body):
        value = self.site.systems[self.service].get(path)
        if value is None:
            return 404, {"error": "not_found"}
        return (503, {"error": "unavailable"}) if value == {"unavailable": True} else (200, value)


def document(path, text):
    # Keep Markdown identical on LF and CRLF checkouts.
    return {"path": path.partition("/contents/")[2], "content": base64.b64encode(text.replace("\r\n", "\n").encode()).decode()}


class Site:
    """All services of one business, with the office as it stands in one case. `hosts` has their ports, `tokens` what each one asks for."""

    def __init__(self, folder, case=None, listen="127.0.0.1", log=None):
        folder, office = Path(folder), Path(folder) / "office"
        self.tickets, self.guide = json.loads((folder / "tickets.json").read_text(encoding="utf-8")), (folder / "README.md").read_text(encoding="utf-8")
        found = [*office.glob("*.md"), *(folder / name for name in ("SCHEMA.md", "SYSTEMS.md")), *(office / case / "records").glob("*")] if case else []
        self.files = {path.name: path.read_text(encoding="utf-8") for path in found if path.is_file()}
        self.systems = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted((office / case / "systems").glob("*.json"))} if case else {}
        self.comments, self.seen, self.log, self.lock = {}, [], log, Lock()
        self.tokens = {name: secrets.token_urlsafe(24) for name in ("records", *self.systems)}
        self.servers, self.ports = [], {}
        for name, kind in (("tracker", Tracker), ("records", Records), *((name, System) for name in self.systems)):
            server = opened(listen, type(kind.__name__, (kind,), {"site": self, "service": name, "token": self.tokens.get(name)}))
            Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
            self.servers.append(server)
            self.ports[name] = server.server_port

    def note(self, **entry):
        with self.lock:
            self.seen.append({"at": time.time(), **entry})
            if self.log:
                with open(self.log, "a", encoding="utf-8") as log:
                    log.write(json.dumps(self.seen[-1], ensure_ascii=False) + "\n")

    def close(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()


def opened(listen, handler):
    for port in PORTS:
        try:
            return ThreadingHTTPServer((listen, port), handler)
        except OSError:
            continue
    raise OSError(f"No free port from {PORTS.start} to {PORTS.stop - 1}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("folder", nargs="?", default=Path(__file__).parent / "truck")
    parser.add_argument("case", nargs="?", help="Which case's office to serve. Without one there is only the tracker.")
    parser.add_argument("--listen", default="127.0.0.1")
    parser.add_argument("--log", help="Write every request to this file.")
    args = parser.parse_args()
    site = Site(args.folder, args.case, args.listen, args.log)
    print(json.dumps({"ports": site.ports, "tokens": site.tokens}), flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        site.close()
