"""HTTP server: the single-page web UI and its JSON API for one or more boards.

Each project is served under `/p/<name>/`. The project list comes from a provider: the
per-user registry for the shared server, or one fixed board for `--solo` and for tests.
"""

from __future__ import annotations

import ipaddress
import json
import mimetypes
import os
import re
import secrets
import signal
import socket
import sys
import threading
import traceback
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from . import __version__
from . import draft as drafts
from . import registry as registries
from . import views as saved_views
from .board import Board, Progress, percent_done
from .errors import BadRequest, BoardError, NotFound, TackdownError
from .links import MAX_FILE_BYTES, allowed_paths, is_url, kind, link_problem, repo_root, servable
from .model import Card, InboxItem
from .checkouts import branch_label, dir_labels
from .checkouts import checkouts as checkout_list
from .registry import Project, Registry, project_name, wanted_name

_METHODS = ("GET", "POST", "PUT", "DELETE")
_MAX_BODY = 1_000_000
_LOCAL_NAMES = ("localhost", "127.0.0.1", "[::1]")
_CARD_ID = re.compile(r"[A-Za-z][A-Za-z0-9]*-[0-9]+")
_DRAFT_ID = re.compile(r"[dD][0-9]+")
_FILES = "/files/"
_PROJECT_PATH = re.compile(r"/p/([^/]+)(/.*)?")
_NO_FILE = "no such file: only files linked from a card are served"
_PICKER_CSS = ("body{font:16px/1.5 system-ui,sans-serif;margin:2rem;color:#222}"
               "table{border-collapse:collapse}th,td{text-align:left;padding:.4rem .9rem;"
               "border-bottom:1px solid #ddd}code{font-size:.9em;color:#555}")
_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
          "webp": "image/webp", "svg": "image/svg+xml", "md": "text/markdown",
          "markdown": "text/markdown", "txt": "text/plain"}
_MIME = mimetypes.MimeTypes()


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_name(header: str | None) -> str | None:
    if not header:
        return None
    header = header.strip().lower()
    if header.startswith("["):
        end = header.find("]")
        return header[:end + 1] if end != -1 else None
    return header.rsplit(":", 1)[0] if ":" in header else header


def _one_line(message: str) -> str:
    return " ".join(message.split())


def _progress(progress: Progress) -> dict:
    return {"counts": progress.counts, "total": progress.total, "percent": progress.percent}


def _inbox_item(item: InboxItem) -> dict:
    return {"id": item.id, "card": item.card, "note": item.note, "time": item.time,
            "sender": item.sender, "batch": item.batch, "summary": item.summary}


def _card_json(card: Card, needs_you: bool) -> dict:
    return {"id": card.id, "title": card.title, "type": card.type, "state": card.state,
            "priority": card.priority, "assignee": card.assignee, "milestone": card.milestone,
            "parent": card.parent, "labels": list(card.labels), "updated": card.updated,
            "summary": card.summary, "next": card.next, "needs_you": needs_you,
            "open_questions": len(card.open_questions())}


def _board_payload(board: Board, project: Project, served: int, checkouts: list | None = None) -> dict:
    version = board.store.version()
    config = board.store.read_config()
    loaded = board.store.read_cards()
    cards = loaded[0]
    status = board.status(config=config, loaded=loaded)
    problems = list(status.problems)
    unacked = []
    for agent in config.agents:
        try:
            held = board.store.read_inbox(agent)
        except BoardError as error:
            problems.append(str(error))
            continue
        unacked += [{**_inbox_item(i), "recipient": agent} for i in held if i.sender == config.human]
    try:
        human_items = [_inbox_item(i) for i in board.store.read_inbox(config.human)]
    except BoardError as error:
        problems.append(str(error))
        human_items = []
    try:
        queue = _draft_payload(board, config)
    except BoardError as error:
        problems.append(str(error))
        queue = []
    try:
        views = saved_views.read_views(board)
    except BoardError as error:
        problems.append(str(error))
        views = []
    return {
        "version": version,
        "project": {"name": project.name, "served": served, "checkouts": checkouts or []},
        "board": {"name": config.name, "human": config.human, "agents": list(config.agents),
                  "summary": config.summary},
        "counts": status.counts,
        "percent": percent_done(status.counts),
        "milestones": [
            {"id": m.milestone.id, "title": m.milestone.title, "state": m.milestone.state,
             "order": m.milestone.order, **_progress(m.progress),
             "epics": [{"id": e.id, "title": e.title, "state": e.state, **_progress(p)}
                       for e, p in m.epics]}
            for m in status.milestones],
        "no_milestone": [{"id": e.id, "title": e.title, "state": e.state, **_progress(p)}
                         for e, p in status.no_milestone],
        "cards": [_card_json(c, board.needs_human(c, config)) for c in cards],
        "inbox": {"human": human_items, "unacked": unacked},
        "views": views,
        "draft": queue,
        "problems": problems,
    }


def _link_json(root: Path, value: str, prefix: str) -> dict:
    if is_url(value):
        return {"value": value, "url": True, "href": value, "exists": None, "kind": "other"}
    valid = link_problem(value) is None
    href = prefix + "/files/" + quote(value) if valid and servable(root, value) is not None else None
    return {"value": value, "url": False, "href": href,
            "exists": valid and (root / value).exists(), "kind": kind(value)}


def _content_type(path: str) -> str:
    extension = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    found = _TYPES.get(extension) or _MIME.guess_type(path, strict=True)[0] or "application/octet-stream"
    return f"{found}; charset=utf-8" if found.startswith("text/") else found


def _file_path(encoded: str) -> str:
    """Decode a /files/ request path segment by segment; refuse anything that is not a plain path."""
    parts = []
    for segment in encoded.split("/"):
        try:
            part = unquote(segment, errors="strict")
        except UnicodeDecodeError:
            raise NotFound(_NO_FILE) from None
        if part in ("", ".", "..") or any(c in part for c in "/\\\0"):
            raise NotFound(_NO_FILE)
        parts.append(part)
    return "/".join(parts)


def _card_payload(board: Board, card_id: str, prefix: str) -> dict:
    if not _CARD_ID.fullmatch(card_id):
        raise BadRequest(f"invalid card id {card_id!r}: expected PREFIX-NUMBER such as TD-12")
    card = board.show(card_id)
    answered = {n.ref for n in card.notes if n.kind == "answer"}
    root = repo_root(board.store.root)
    return {**_card_json(card, board.needs_human(card)), "created": card.created, "body": card.body,
            "links": [_link_json(root, value, prefix) for value in card.links],
            "notes": [{"id": n.id, "time": n.time, "author": n.author, "kind": n.kind, "ref": n.ref,
                       "text": n.text, "open": n.kind == "question" and n.id not in answered}
                      for n in card.notes]}


def _draft_payload(board: Board, config=None) -> list[dict]:
    warnings = drafts.draft_warnings(board, config)
    return [{**item, "warnings": warnings.get(item["id"], [])} for item in drafts.draft_list(board)]


def _with_warnings(board: Board, item: dict) -> dict:
    return {**item, "warnings": drafts.draft_warnings(board).get(item["id"], [])}


def _text(body: dict, name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str):
        raise BadRequest(f"{name} must be a string")
    return value


class _Handler(BaseHTTPRequestHandler):
    server_version = "tackdown"
    timeout = 30
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    # -- plumbing --------------------------------------------------------

    def _send(self, status: int, payload: object = None, *, raw: bytes | None = None,
              content_type: str = "application/json", headers: dict | None = None) -> None:
        if raw is None and payload is not None:
            raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if self._body_pending:
            self.send_header("Connection", "close")
            self.close_connection = True
        if raw is not None:
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(raw or b"")))
        self.end_headers()
        if raw and self.command != "HEAD":
            self.wfile.write(raw)

    _body_pending = False

    def _error(self, status: int, message: str) -> None:
        self._send(status, {"error": _one_line(message)})

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise BadRequest("invalid Content-Length") from None
        if length < 0:
            raise BadRequest("invalid Content-Length")
        if length > _MAX_BODY:
            raise _TooLarge(f"request body is larger than {_MAX_BODY} bytes")
        raw = self.rfile.read(length) if length else b""
        self._body_pending = False
        if not raw.strip():
            return {}
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise BadRequest("request body is not valid JSON") from None
        if not isinstance(body, dict):
            raise BadRequest("request body must be a JSON object")
        return body

    def _handle(self, method: str) -> None:
        try:
            self._body_pending = (self.headers.get("Content-Length") or "0").strip() not in ("", "0")
            if self.server.loopback and _host_name(self.headers.get("Host")) not in _LOCAL_NAMES:
                return self._error(403, "request refused: Host must be localhost, 127.0.0.1 or [::1]")
            if method != "GET":
                kind = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if kind != "application/json":
                    return self._error(415, "Content-Type must be application/json")
            url = urlsplit(self.path)
            raw_path = url.path
            if raw_path == "/" and method == "GET":
                return self._index()
            if raw_path == "/api/server" and method == "GET":
                return self._send(200, {"tackdown": __version__, "pid": os.getpid(),
                                        "projects": [p.name for p in self._projects()]})
            if raw_path == "/api/server/stop" and method == "POST":
                return self._stop()
            match = _PROJECT_PATH.fullmatch(raw_path)
            if match is None:
                raise NotFound(f"no such endpoint: {method} {unquote(raw_path)}")
            name, rest = unquote(match[1]), match[2]
            projects = self._projects()
            self.project = next((p for p in projects if p.name == name), None)
            if self.project is None:
                if (rest or "").startswith("/api/") or method != "GET":
                    raise NotFound(f"no such project: {name}")
                return self._no_project(name)
            if rest is None:
                if method != "GET":
                    raise NotFound(f"no such endpoint: {method} {unquote(raw_path)}")
                location = registries.project_path(name) + (f"?{url.query}" if url.query else "")
                return self._send(301, headers={"Location": location})
            self.prefix = registries.project_path(name).rstrip("/")
            self.served = len(projects)
            self.projects_now = projects
            if method == "GET" and rest.startswith(_FILES):
                return self._send_file(rest[len(_FILES):])
            self._route(method, unquote(rest))
        except _TooLarge as error:
            self._error(413, str(error))
        except NotFound as error:
            self._error(404, str(error))
        except BadRequest as error:
            self._error(400, str(error))
        except drafts.DraftInvalid as error:
            self._error(409, str(error))
        except TackdownError as error:
            self._error(500, str(error))
        except Exception as error:
            print(f"tackdown: unexpected {type(error).__name__}: {error}", file=sys.stderr)
            traceback.print_exc()
            self._error(500, "internal error")

    def send_error(self, code, message=None, explain=None):
        if code == 501 and self.command and self.command not in _METHODS:
            self._body_pending = (self.headers.get("Content-Length") or "0").strip() not in ("", "0")
            self.send_response(405)
            self.send_header("Allow", ", ".join(_METHODS))
            return self._respond_405()
        super().send_error(code, message, explain)

    def _respond_405(self) -> None:
        raw = json.dumps({"error": f"method not allowed: {_one_line(self.command)}"}).encode()
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    # -- server-wide routes -----------------------------------------------

    def _projects(self) -> list[Project]:
        return self.server.projects.projects()

    def _stop(self) -> None:
        self._read_body()
        given = self.headers.get(registries.TOKEN_HEADER) or ""
        token = self.server.token
        if not token or not secrets.compare_digest(given.encode(), token.encode()):
            return self._error(403, f"request refused: wrong or missing {registries.TOKEN_HEADER}")
        self._send(200, {"stopped": True})
        threading.Thread(target=self.server.shutdown, daemon=True).start()

    def _html(self, status: int, title: str, body: str) -> None:
        page = (f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
                f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                f"<title>{escape(title)}</title><style>{_PICKER_CSS}</style></head>"
                f"<body><h1>{escape(title)}</h1>{body}</body></html>\n")
        self._send(status, raw=page.encode(), content_type="text/html")

    def _no_project(self, name: str) -> None:
        self._html(404, "tackdown", f"<p>No project named <code>{escape(name)}</code> is served. "
                                    f"<a href=\"/\">All projects</a></p>")

    def _index(self) -> None:
        projects = self._projects()
        if len(projects) == 1:
            return self._send(302, headers={"Location": registries.project_path(projects[0].name)})
        if not projects:
            return self._html(200, "tackdown", "<p>No projects are registered. "
                                               "Run <code>tackdown serve</code> in a project.</p>")
        groups: dict[str, list[Project]] = {}
        for project in sorted(projects, key=lambda p: (p.group, p.name != p.group, p.name)):
            groups.setdefault(project.group, []).append(project)
        rows = []
        for group, members in groups.items():
            grouped = len(members) > 1
            labels = dir_labels(members)
            if grouped:
                rows.append(f"<tr class=\"group\"><th colspan=\"4\">{escape(group)}</th></tr>")
            for project in members:
                board = Board(project.dir)
                try:
                    title = board.store.read_config().name
                    counts = board.status().counts
                    states = " ".join(f"{state} {count}" for state, count in counts.items())
                except BoardError as error:
                    title, states = "", f"unreadable: {_one_line(str(error))}"
                href = registries.project_path(project.name)
                label = project.name
                if grouped:
                    branch = branch_label(project.dir)
                    label = labels[project.name] + (f" ({branch})" if branch else "")
                rows.append(f"<tr><td><a href=\"{escape(href)}\">{escape(label)}</a></td>"
                            f"<td>{escape(title)}</td><td><code>{escape(str(project.dir))}</code></td>"
                            f"<td>{escape(states)}</td></tr>")
        table = ("<table><thead><tr><th>Project</th><th>Board</th><th>Directory</th><th>Cards</th></tr>"
                 "</thead><tbody>" + "".join(rows) + "</tbody></table>")
        self._html(200, "tackdown", table)

    # -- one project -----------------------------------------------------

    def _send_file(self, encoded: str) -> None:
        board = Board(self.project.dir)
        relative = _file_path(encoded)
        cards, _ = board.store.read_cards()
        if relative not in allowed_paths(cards):
            raise NotFound(_NO_FILE)
        target = servable(repo_root(board.store.root), relative)
        if target is None:
            raise NotFound(_NO_FILE)
        try:
            handle = open(target, "rb")
        except OSError:
            raise NotFound(_NO_FILE) from None
        with handle:
            size = os.fstat(handle.fileno()).st_size
            if size > MAX_FILE_BYTES:
                raise NotFound(_NO_FILE)
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", _content_type(relative))
            self.send_header("Content-Length", str(size))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox")
            self.end_headers()
            remaining = size
            while remaining > 0:
                chunk = handle.read(min(65536, remaining))
                if not chunk:
                    self.close_connection = True
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    # -- routes ----------------------------------------------------------

    def _route(self, method: str, path: str) -> None:
        board = Board(self.project.dir)
        parts = path.split("/")
        if method == "GET":
            if path == "/":
                page = resources.files("tackdown").joinpath("web", "index.html").read_bytes()
                return self._send(200, raw=page, content_type="text/html")
            if path == "/api/version":
                return self._send(200, {"version": board.store.version()})
            if path == "/api/board":
                return self._send(200, _board_payload(board, self.project, self.served,
                                                       checkout_list(self.project, self.projects_now)))
            if path == "/api/draft":
                return self._send(200, _draft_payload(board))
            if len(parts) == 4 and parts[:3] == ["", "api", "card"]:
                return self._send(200, _card_payload(board, parts[3], self.prefix))
        elif path == "/api/draft" and method == "POST":
            body = self._read_body()
            card = _text(body, "card")
            if not _CARD_ID.fullmatch(card):
                raise BadRequest(f"invalid card id {card!r}: expected PREFIX-NUMBER such as TD-12")
            to = body.get("to")
            if to is not None and not isinstance(to, str):
                raise BadRequest("to must be a string")
            item = drafts.draft_add(board, card, _text(body, "action"), _text(body, "value"), to)
            return self._send(201, _with_warnings(board, item))
        elif path == "/api/submit" and method == "POST":
            self._read_body()
            try:
                result = drafts.submit(board)
            except drafts.SubmitFailed as error:
                return self._send(409, {"failed": [{"id": i, "reason": r} for i, r in error.failed]})
            return self._send(200, {"applied": result.applied, "skipped": result.skipped,
                                    "time": result.time, "warnings": result.warnings})
        elif path == "/api/ack" and method == "POST":
            items = self._read_body().get("items")
            if not (items == "all" or isinstance(items, list) and all(isinstance(i, str) for i in items)):
                raise BadRequest("items must be a list of item ids or \"all\"")
            result = board.ack(items, actor=board.store.read_config().human)
            return self._send(200, {"removed": result.removed, "missing": result.missing,
                                    "warnings": result.warnings})
        elif path == "/api/views" and method == "PUT":
            body = self._read_body()
            unknown = [key for key in body if key != "views"]
            if unknown:
                raise BadRequest(f"unknown key {unknown[0]!r}: use views")
            result = saved_views.save_views(board, body.get("views"))
            return self._send(200, {"views": result.views, "warnings": result.warnings})
        elif len(parts) == 4 and parts[:3] == ["", "api", "draft"] and method in ("PUT", "DELETE"):
            if not _DRAFT_ID.fullmatch(parts[3]):
                raise BadRequest(f"invalid draft id {parts[3]!r}: expected d followed by a number")
            if method == "PUT":
                value = _text(self._read_body(), "value")
                item = drafts.draft_update(board, parts[3], value)
                return self._send(200, _with_warnings(board, item))
            drafts.draft_delete(board, parts[3])
            return self._send(204)
        raise NotFound(f"no such endpoint: {method} {path}")


class _TooLarge(BadRequest):
    pass


class SoloProjects:
    """A fixed project list of one board, for `serve --solo` and for tests."""

    def __init__(self, board_dir: str | Path, name: str | None = None):
        if name is None:
            try:
                name = wanted_name(board_dir)          # board.md `project`, else the directory name
            except BoardError:
                name = project_name(board_dir)         # the page reports the board.md error itself
        self.project = Project(name, Path(board_dir))

    def projects(self) -> list[Project]:
        return [self.project]


RESTORE_LOCK_TIMEOUT = 0.5   # a request does not wait long for the registry lock to restore the entry


class RegistryProjects:
    """The registered projects that still hold a board, read again on every call.

    While `entry` is set (the running server's own registry entry), a read that finds no
    server entry writes it again, so a lost entry does not leave the server unmanageable.
    """

    def __init__(self, registry: Registry):
        self.registry = registry
        self.entry: dict | None = None

    def projects(self) -> list[Project]:
        data = self.registry.read()
        entry = self.entry
        if entry is not None and data["server"] is None:
            try:
                self.registry.restore_server(entry, lambda: self.entry is entry, RESTORE_LOCK_TIMEOUT)
            except BoardError as error:
                print(f"tackdown: cannot restore the server entry: {error}", file=sys.stderr, flush=True)
        return registries.served_projects(data)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second server bind a port in use; the bind must fail there.
    allow_reuse_address = os.name != "nt"
    projects: SoloProjects | RegistryProjects
    loopback: bool
    token: str | None = None


def make_server(projects: SoloProjects | RegistryProjects | str | Path, host: str | None = None,
                port: int | None = None) -> ThreadingHTTPServer:
    """Bind a server. `projects` is a provider with a `projects()` method, or one board directory.

    `host` and `port` default to the registry's DEFAULT_HOST and DEFAULT_PORT, read at call time.
    """
    host = host or registries.DEFAULT_HOST
    port = registries.DEFAULT_PORT if port is None else port
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    cls = type("_BoundServer", (_Server,), {"address_family": family})
    server = cls((host, port), _Handler)
    server.projects = projects if hasattr(projects, "projects") else SoloProjects(projects)
    server.loopback = _is_loopback(host)
    return server


def _bind(projects, host: str, port: int) -> ThreadingHTTPServer:
    try:
        return make_server(projects, host, port)
    except OSError as error:
        raise BoardError(f"cannot listen on {host}:{port}: {error.strerror or error}") from error


def _address(server: ThreadingHTTPServer) -> tuple[str, int]:
    return server.server_address[0], server.server_address[1]


def _serve_forever(server: ThreadingHTTPServer) -> None:
    if not server.loopback:
        print("tackdown: bound to a non-loopback address; the page has no access control", flush=True)
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, _exit_on_signal)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _exit_on_signal(signum, frame):
    raise SystemExit(0)


def run_solo(board_dir: Path, host: str, port: int) -> None:
    """Serve one board in the foreground without reading or writing the registry."""
    config = Board(board_dir).store.read_config()
    provider = SoloProjects(board_dir)
    server = _bind(provider, host, port)
    shown_host, shown_port = _address(server)
    url = registries.project_url({"host": shown_host, "port": shown_port}, provider.project.name)
    print(f"tackdown: serving {config.name} at {url}", flush=True)
    _serve_forever(server)


def run_shared(registry: Registry, host: str, port: int, project: Project | None = None) -> None:
    """Run the shared server in the foreground: bind, record it in the registry, serve, clear the entry."""
    provider = RegistryProjects(registry)
    server = _bind(provider, host, port)
    shown_host, shown_port = _address(server)
    token = secrets.token_urlsafe(32)
    server.token = token
    entry = {"pid": os.getpid(), "host": shown_host, "port": shown_port, "token": token,
             "started": registries.now()}
    try:
        registry.set_server(entry)
        provider.entry = entry
    except BaseException:
        server.server_close()
        raise
    if project is not None:
        print(f"tackdown: serving {project.name} at {registries.project_url(entry, project.name)}", flush=True)
    else:
        print(f"tackdown: page server at {registries.base_url(entry)}", flush=True)
    try:
        _serve_forever(server)
    finally:
        provider.entry = None
        try:
            registry.clear_server(entry["pid"], token)
        except BoardError as error:
            print(f"tackdown: {error}", file=sys.stderr, flush=True)
