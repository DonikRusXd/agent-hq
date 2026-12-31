"""Jarvis HQ: explicit local work coordination, no remote model integration."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sqlite3
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer

import workboard as board

ROOT = Path(__file__).resolve().parent
DEFAULT_PROJECT = "workspace"
PUBLIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
MAX_BODY = 64 * 1024


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON key")
        obj[key] = value
    return obj


def _reject_constant(_):
    raise ValueError("Non-finite JSON number")


def data_dir(explicit=None):
    value = explicit or os.environ.get("JARVIS_HQ_DATA_DIR")
    if value:
        return Path(value).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return (base / "JarvisHQ-OSS").resolve()


def projects():
    with board.tx() as c:
        return sorted({DEFAULT_PROJECT, *(r[0] for r in c.execute("select project from contexts"))})


def state():
    snapshot = board.listing(include_status=True)
    snapshot["projects"] = sorted({DEFAULT_PROJECT,
                                   *(entry["project"] for entry in snapshot["contexts"])})
    return snapshot


def dispatch(action, args):
    """Manual operation only: all label, scope and report strings are inert data."""
    if type(args) is not dict:
        raise ValueError("Expected a JSON object")
    if action == "project":
        name = board._name(args.get("name"), 120)
        return board.context(name, args.get("summary", ""), [name])
    if action == "create":
        return board.create(args, projects())
    if action == "claim-next":
        return board.claim_next(args.get("agent", "operator"),
                                project=args.get("project"), role=args.get("role"))
    task = args.get("id")
    if not isinstance(task, str) or not task or len(task) > 64:
        raise ValueError("Select a task")
    if action == "readiness":
        return board.readiness(task)
    if action == "handoff":
        item = board.detail(task)
        return {"format": "jarvis-hq-handoff/v1", "task": item["task"],
                "context": item["context"], "mode": "manual"}
    agent, text = args.get("agent"), args.get("text", "")
    if action == "claim":
        return board.claim(task, agent)
    if action == "report":
        return board.progress(task, agent, text, kind=args.get("kind", "progress"),
                              outcome=args.get("outcome"))
    if action == "submit":
        return board.submit(task, agent, text)
    if action == "review":
        return board.review(task, args.get("decision"), text, args.get("actor", "operator"))
    if action == "delegate":
        return board.delegate(task, agent, args, projects())
    if action == "block":
        return board.block(task, agent, text)
    if action == "requeue":
        return board.requeue(task)
    if action == "cancel":
        return board.cancel(task)
    raise ValueError("Unknown operation")


class BoardServer(ThreadingHTTPServer):
    """Only one local board may own a chosen address/port."""
    allow_reuse_address = False
    allow_reuse_port = False

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # HTTPServer.server_bind calls socket.getfqdn(), which can block on
        # reverse DNS even though this server always uses numeric loopback.
        # Preserve TCPServer's socket options and bind; name the actual local
        # endpoint directly instead of performing an unnecessary DNS lookup.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Handler(BaseHTTPRequestHandler):
    server_version = "JarvisHQ"
    sys_version = ""
    def log_message(self, *_):
        pass  # Never log submitted paths, bodies, or HTTP headers.

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def reply(self, code, data, content_type="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; img-src 'none'; object-src 'none'; "
                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        host = f"127.0.0.1:{self.server.server_port}"
        origins = self.headers.get_all("Origin", [])
        ok = self.headers.get_all("Host", []) == [host] and (
            not origins or origins == [f"http://{host}"])
        if not ok:
            self.reply(HTTPStatus.FORBIDDEN, {"error": "Use the printed loopback address"})
        return ok

    def do_GET(self):
        if not self.local():
            return
        if self.path == "/api/state":
            try:
                self.reply(200, {**state(), "csrf": self.server.csrf})
            except (OSError, sqlite3.Error):
                self.reply(500, {"error": "Board storage is unavailable"})
        elif self.path in PUBLIC:
            name, mime = PUBLIC[self.path]
            try:
                data = (ROOT / "web" / name).read_bytes()
            except OSError:
                self.reply(500, {"error": "Public assets unavailable"})
                return
            self.reply(200, data, mime)
        else:
            self.reply(404, {"error": "Not found"})

    def do_POST(self):
        if not self.local():
            return
        if self.path != "/api/action":
            self.reply(404, {"error": "Not found"})
            return
        origin = f"http://127.0.0.1:{self.server.server_port}"
        sent = self.headers.get_all("X-HQ-CSRF", [])
        if (self.headers.get_all("Origin", []) != [origin] or len(sent) != 1
                or not sent[0].isascii() or not secrets.compare_digest(sent[0], self.server.csrf)):
            self.reply(403, {"error": "Refresh the local dashboard and try again"})
            return
        if (len(self.headers.get_all("Content-Type", [])) != 1 or
                self.headers.get_content_type() != "application/json"):
            self.reply(415, {"error": "Expected application/json"})
            return
        lengths = self.headers.get_all("Content-Length", [])
        if (self.headers.get_all("Transfer-Encoding", []) or len(lengths) != 1 or
                len(lengths[0]) > 8 or not lengths[0].isascii() or not lengths[0].isdigit()):
            self.reply(400, {"error": "Invalid request length"})
            return
        length = int(lengths[0])
        if length > MAX_BODY:
            self.reply(413, {"error": "Request too large"})
            return
        try:
            raw = self.rfile.read(length)
        except TimeoutError:
            self.reply(408, {"error": "Request body timed out"})
            return
        if len(raw) != length:
            self.reply(400, {"error": "Incomplete request body"})
            return
        try:
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                              parse_constant=_reject_constant)
            if type(body) is not dict or type(body.get("action")) is not str:
                raise ValueError("Expected an action")
            # Reject unpaired surrogates/non-finite floats (including overflow
            # of valid exponent syntax) before persisting or writing JSON.
            json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            result = dispatch(body["action"], body)
            self.reply(200, result)
        except (ValueError, RecursionError) as exc:
            self.reply(400, {"error": str(exc) if not isinstance(exc, RecursionError) else "Invalid JSON"})
        except (TypeError, KeyError, OverflowError):
            self.reply(400, {"error": "Invalid field type"})
        except (OSError, sqlite3.Error):
            self.reply(500, {"error": "Board storage is unavailable"})


def arg_parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", help="dedicated directory for this board's SQLite database")
    sub = p.add_subparsers(dest="action", required=True)
    server = sub.add_parser("serve", help="start the loopback dashboard; Ctrl+C to stop")
    server.add_argument("--port", type=int, default=0, help="0 selects a free port")
    sub.add_parser("list", help="show board, readiness, contexts, role labels, and voluntary activity")
    next_task = sub.add_parser("claim-next", help="claim the oldest ready task that matches filters")
    next_task.add_argument("--agent", default="operator", help="assignee label (default: operator)")
    next_task.add_argument("--project", help="only consider tasks in this project")
    next_task.add_argument("--role", choices=board.ROLES, help="only consider tasks with this role")
    ready = sub.add_parser("readiness", help="explain why a task can or cannot be claimed now")
    ready.add_argument("id")
    add = sub.add_parser("project", help="add or update a named local project")
    add.add_argument("--name", required=True)
    add.add_argument("--summary", default="")
    for command in ("create", "delegate", "claim", "report", "submit", "review",
                    "block", "requeue", "cancel", "handoff"):
        opt = sub.add_parser(command)
        if command != "create":
            opt.add_argument("id")
        if command in ("create", "delegate"):
            opt.add_argument("--title", required=True)
            opt.add_argument("--description", required=True)
            opt.add_argument("--role", choices=board.ROLES, default="executor")
            opt.add_argument("--file", dest="files", action="append", default=[])
            opt.add_argument("--depends-on", action="append", default=[])
            if command == "create":
                opt.add_argument("--project", default=DEFAULT_PROJECT)
        if command in ("claim", "delegate", "report", "block", "submit"):
            opt.add_argument("--agent", required=True)
        if command in ("submit", "report", "block", "review"):
            opt.add_argument("--text", required=command != "review", default="")
        if command == "report":
            opt.add_argument("--kind", choices=board.REPORT_KINDS, default="progress")
            opt.add_argument("--outcome", choices=board.REPORT_OUTCOMES)
        if command == "review":
            opt.add_argument("--actor", required=True)
            opt.add_argument("--decision", choices=("accepted", "changes"), required=True)
    return p


def main(argv=None):
    ns = arg_parser().parse_args(argv)
    board.DB = data_dir(ns.data_dir) / "board.sqlite3"
    try:
        if ns.action == "serve":
            if not 0 <= ns.port <= 65535:
                raise ValueError("Port must be in 0..65535")
            board.status()  # Fail immediately if the chosen directory cannot be used.
            with BoardServer(("127.0.0.1", ns.port), Handler) as server:
                server.csrf = secrets.token_urlsafe(32)
                print(f"http://127.0.0.1:{server.server_port}/", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
        else:
            result = state() if ns.action == "list" else dispatch(ns.action, vars(ns))
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # Machine-to-machine handoffs are always UTF-8, including Windows pipes.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
