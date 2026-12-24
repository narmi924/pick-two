"""Loopback-only review. An unguessable fragment authorizes one operator and one list of runs."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import subprocess
import time

from .review import Moved, findings, load, release, since, thread
from .runtime import ROOT

ASSETS = {"/": ("review.html", "text/html; charset=utf-8"),
          "/common.js": ("common.js", "text/javascript; charset=utf-8"),
          "/review.js": ("review.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"),
          "/icon.svg": ("icon.svg", "image/svg+xml"),
          **{f"/{font}.woff2": (f"{font}.woff2", "font/woff2") for font in ("besley", "cabin", "courier-prime")}}


def item(identity):
    """One held ticket as the page shows it: what the customer wrote, why nothing went out, and what the records room found."""
    run = load(identity)
    if not run.get("review") or run["dismissed"]:
        raise ValueError(f"{identity} has no draft for review.")
    seen, changed = run["seen"], False
    if run["source"] == "github":
        current = thread(run["public"], run["issue"], allow_closed=True)
        changed = any(current[k] != seen[k] for k in ("title", "body", "user")) or since(current["comments"], run) != seen["comments"]
        seen = current
    return {"id": identity, "public": run["public"], "issue": run["issue"], "source": run["source"], "order": run["order"], "verified": run["verified"],
            "seen": seen, "reason": "issue changed before posting" if changed else run["review"]["reason"], "draft": run["review"]["draft"], "now": run["review"]["now"], "told": run.get("told"), "grounds": run["review"].get("grounds") or [], "struck": run["review"].get("struck") or [],
            "problems": run["review"].get("problems") or [], **findings(run), "guide": run["guide"] if run["source"] == "workshop" else None,
            "released": run.get("released"), "attempt": run.get("attempt"),
            "attempted": bool(run.get("released") or "attempt" in run or seen.get("state") == "closed")}


def gather(identities):
    """Everything that can be shown. A deleted issue or a flooded thread leaves only its own draft out."""
    queue = {}
    for name in dict.fromkeys(identities):
        try:
            queue[name] = item(name)
        except (KeyError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            print(f"Left out {name}: {exc}")
    return queue


def serve(identities):
    queue = gather(identities)
    if not queue:
        return
    expires = time.monotonic() + 900
    key = secrets.token_urlsafe(32)

    class Review(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, obj, kind="application/json; charset=utf-8"):
            body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                             "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            return (self.headers.get("Host") == host
                    and secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key)
                    and time.monotonic() < expires)

        def do_GET(self):
            if self.path in ASSETS and self.headers.get("Host") == host:
                file, kind = ASSETS[self.path]
                return self.send(200, (ROOT / "web" / file).read_bytes(), kind)
            if self.path == "/queue" and self.authorized():
                return self.send(200, list(queue.values()))
            self.send(403, {})

        def do_POST(self):
            nonlocal expires
            if (self.path != "/release" or self.headers.get("Origin") != "http://" + host
                    or self.headers.get_content_type() != "application/json" or not self.authorized()):
                return self.send(403, {"error": "This private link is invalid or expired."})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16000:
                    raise ValueError("Invalid request size.")
                req = json.loads(self.rfile.read(size))
                row = queue[req["id"]]
                if (req["repo"], req["issue"]) != (row["public"], row["issue"]):
                    raise ValueError("Destination mismatch.")
                now = req.get("now") is True
                try:
                    result = release(row["id"], req["text"], seen=row["seen"] if row["source"] == "github" else None, knowing=req.get("knowing"), now=now)
                except Moved as moved:
                    # Nothing was sent. The page shows what is different now, and the maintainer decides about the text again.
                    return self.send(409, {"error": str(moved), "moved": {"kind": moved.kind, "why": moved.why, "now": moved.now, "notes": moved.notes, "state": moved.state}})
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
                    attempt = load(row["id"]).get("attempt")
                    if not attempt:
                        raise
                    row.update(attempt=attempt, attempted=True)
                    return self.send(409, {"error": "Delivery uncertain. Check GitHub.", "attempt": attempt})
                # After the short text the ticket stays, because the reply is still to come.
                row.update({"told": result} if now else {"released": result, "attempted": True})
                expires = time.monotonic() + 900      # a long queue shouldn't run out while you work through it
            except FileExistsError:
                return self.send(409, {"error": "Already attempted. Inspect the thread before acting."})
            except (RuntimeError, ValueError) as exc:
                return self.send(409, {"error": str(exc)})
            except (KeyError, TypeError, OSError, subprocess.SubprocessError):
                return self.send(400, {"error": "Cannot confirm delivery. Inspect the thread before acting."})
            self.send(200, result)

    with ThreadingHTTPServer(("127.0.0.1", 0), Review) as server:
        host = f"127.0.0.1:{server.server_port}"
        print("Private review link, valid for 15 minutes after your last reply. Keep it local. Ctrl+C to stop.")
        print(f"http://{host}/#{key}", flush=True)
        server.timeout = 1
        try:
            while time.monotonic() < expires:
                server.handle_request()
        except KeyboardInterrupt:
            pass
