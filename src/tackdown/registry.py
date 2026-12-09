"""Per-user registry of projects and of the shared page server (design section 16).

The registry is `registry.json` in the per-user state directory. Only the page server and
`tackdown serve` use it; the command line operations, the MCP tools and the Python API do not.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from .errors import BoardError
from .store import Store

STATE_ENV = "TACKDOWN_STATE_DIR"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8737
REGISTRY_FILE = "registry.json"
LOG_FILE = "server.log"
TOKEN_HEADER = "X-Tackdown-Token"
START_TIMEOUT = 5.0
EXIT_GRACE = 1.0          # how long to wait for a race winner after our own child exited
_HEALTH_TIMEOUT = 1.0     # per socket operation
_REQUEST_DEADLINE = 1.5   # for a whole request to a server
_MAX_ANSWER = 65536       # bytes read from an answer
_SERVER_KEYS = {"pid": int, "host": str, "port": int, "token": str, "started": str}
_UNSAFE = re.compile(r"[^a-z0-9._-]")
_DETACHED: list[subprocess.Popen] = []   # kept so a running child is never garbage-collected


def state_dir(env: Mapping[str, str] = os.environ, platform: str = sys.platform) -> Path:
    """The per-user state directory: TACKDOWN_STATE_DIR, else the platform's location."""
    if env.get(STATE_ENV):
        return Path(env[STATE_ENV])
    home = Path.home()
    if platform == "darwin":
        return home / "Library" / "Application Support" / "tackdown"
    if platform == "win32":
        base = env.get("LOCALAPPDATA")
        return (Path(base) if base else home / "AppData" / "Local") / "tackdown"
    xdg = env.get("XDG_STATE_HOME")
    return (Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".local" / "state") / "tackdown"


def project_name(board_dir: str | Path) -> str:
    """The name of the directory that holds the board directory, made safe for a URL."""
    name = _UNSAFE.sub("-", Path(board_dir).resolve().parent.name.lower())
    return name if name.strip(".") else "project"


def wanted_name(board_dir: str | Path) -> str:
    """The name a board asks for: `project` in its board.md when set, else `project_name`.

    Raises BoardError when board.md cannot be read or is invalid."""
    return Store(Path(board_dir)).read_config().project or project_name(board_dir)


def _normalised(name: str) -> str:
    name = _UNSAFE.sub("-", name.lower())
    return name if name.strip(".") else ""


def _distinct_dirname(wanted: str, board_dir: str | Path) -> str:
    """`project_name` of the directory, or of its parent when that equals `wanted`; when the parent
    is empty or equal too, `wanted` itself (the number rule then separates them)."""
    own = project_name(board_dir)
    if own != wanted:
        return own
    parent = _normalised(Path(board_dir).resolve().parent.parent.name)
    return parent if parent and parent != wanted else wanted


def checkout_name(wanted: str, board_dir: str | Path, taken: set[str]) -> str:
    """The registered name for a directory whose wanted name is `wanted` (design section 19).

    `wanted` when no other entry has it; otherwise `<wanted>@<dirname>`, with `-2`, `-3`, ...
    appended to that when it is taken too. `<dirname>` is `project_name` of the directory; when that
    equals `wanted`, the normalised name of the directory's parent (`_distinct_dirname`)."""
    if wanted not in taken:
        return wanted
    base = f"{wanted}@{_distinct_dirname(wanted, board_dir)}"
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base}-{n}"
    return name


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _one_line(text: object) -> str:
    return " ".join(str(text).split())


_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _write_private(path: Path, text: str) -> None:
    """Write atomically; the file is readable by the owner only from the moment it exists."""
    temp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    with contextlib.suppress(FileNotFoundError):
        temp.unlink()       # a leftover file or planted link: never write through it
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
        with open(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temp.unlink()


@dataclass(frozen=True)
class Project:
    name: str
    dir: Path
    group: str = ""             # the wanted name shared by the checkouts of one project; default: name

    def __post_init__(self) -> None:
        if not self.group:
            object.__setattr__(self, "group", self.name)


def _valid_server(entry: object) -> bool:
    return isinstance(entry, dict) and all(type(entry.get(k)) is t for k, t in _SERVER_KEYS.items())


def _valid_project(entry: object) -> bool:
    return (isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"] != ""
            and isinstance(entry.get("dir"), str) and Path(entry["dir"]).is_absolute())


def _normalise(data: dict) -> dict:
    """Keep unknown keys; null an invalid server entry; drop only invalid project entries.

    A registry written by another tackdown version keeps its projects and its server entry.
    """
    data = dict(data)
    if not _valid_server(data.get("server")):
        data["server"] = None
    projects = data.get("projects")
    data["projects"] = [p for p in projects if _valid_project(p)] if isinstance(projects, list) else []
    return data


def _served(entry: dict) -> bool:
    return (Path(entry["dir"]) / "board.md").is_file()


def served_projects(data: dict) -> list[Project]:
    return [Project(p["name"], Path(p["dir"]), p["group"] if isinstance(p.get("group"), str) else "")
            for p in data["projects"] if _served(p)]


class Registry:
    def __init__(self, directory: str | Path | None = None):
        self.dir = Path(directory) if directory is not None else state_dir()
        self.path = self.dir / REGISTRY_FILE
        self.log = self.dir / LOG_FILE

    # -- reading ---------------------------------------------------------

    def _load(self) -> tuple[dict, bool]:
        """The registry content and whether the file was unparsable. A missing file is empty.

        Unparsable means: not UTF-8, not JSON, or a top level that is not an object.
        """
        empty = {"server": None, "projects": []}
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return empty, False
        except (OSError, UnicodeDecodeError) as error:
            if isinstance(error, UnicodeDecodeError):
                return empty, True
            raise BoardError(f"cannot read {self.path}: {error.strerror or error}") from error
        try:
            data = json.loads(text)
        except ValueError:
            return empty, True
        return (_normalise(data), False) if isinstance(data, dict) else (empty, True)

    def read(self) -> dict:
        return self._load()[0]

    def projects(self) -> list[Project]:
        """Registered projects whose directory still holds a board."""
        return served_projects(self.read())

    def server(self) -> dict | None:
        return self.read()["server"]

    # -- writing ---------------------------------------------------------

    def ensure_dir(self) -> None:
        if self.dir.is_dir():
            return
        try:
            self.dir.mkdir(parents=True, mode=0o700)
            if os.name == "posix":
                os.chmod(self.dir, 0o700)
        except FileExistsError:
            if not self.dir.is_dir():
                raise BoardError(f"state directory {self.dir} is not a directory") from None
        except OSError as error:
            raise BoardError(f"cannot create the state directory {self.dir}: "
                             f"{error.strerror or error}") from error

    @contextlib.contextmanager
    def _writing(self, lock_timeout: float = 10.0) -> Iterator[dict]:
        """Lock, load, drop projects that no longer hold a board, yield, then write atomically."""
        self.ensure_dir()
        if not os.access(self.dir, os.W_OK):
            raise BoardError(f"the state directory {self.dir} is not writable")
        lock = Store(self.dir).lock(timeout=lock_timeout)
        try:
            lock.__enter__()
        except BoardError:
            raise BoardError(f"the registry in {self.dir} is locked by another tackdown process") from None
        except OSError as error:
            raise BoardError(f"cannot lock the registry in {self.dir}: {error.strerror or error}") from error
        try:
            data, bad = self._load()
            if bad:
                os.replace(self.path, self.path.with_name(REGISTRY_FILE + ".bad"))
            data["projects"] = [p for p in data["projects"] if _served(p)]
            yield data
            _write_private(self.path, json.dumps(data, indent=2) + "\n")
        except OSError as error:
            raise BoardError(f"cannot write {self.path}: {error.strerror or error}") from error
        finally:
            lock.__exit__(None, None, None)

    def register(self, board_dir: str | Path) -> Project:
        """Add a board directory under its wanted name (`wanted_name`), grouped with the other
        checkouts of that name (design section 19).

        The first directory of a group is named `<wanted>`, a later one `<wanted>@<dirname>`.
        A directory already registered keeps its name while its group is its wanted name; when the
        wanted name changed (board.md `project` added, changed or removed), the entry is renamed
        under the new group. When board.md cannot be read, an entry keeps its name and a new entry
        uses the directory name.
        """
        resolved = Path(board_dir).resolve()
        try:
            wanted: str | None = wanted_name(resolved)
        except (BoardError, OSError):
            wanted = None           # board.md is unreadable: the page reports the error, registration goes on
        with self._writing() as data:
            for entry in data["projects"]:
                if Path(entry["dir"]) == resolved:
                    group = entry["group"] if isinstance(entry.get("group"), str) else entry["name"]
                    if wanted is not None and group != wanted:
                        taken = {p["name"] for p in data["projects"] if p is not entry}
                        entry["name"] = checkout_name(wanted, resolved, taken)
                        group = wanted
                    entry["group"] = group
                    return Project(entry["name"], resolved, group)
            group = wanted or project_name(resolved)
            name = checkout_name(group, resolved, {p["name"] for p in data["projects"]})
            data["projects"].append({"name": name, "dir": str(resolved), "group": group})
            return Project(name, resolved, group)

    def unregister(self, board_dir: str | Path) -> Project | None:
        resolved = Path(board_dir).resolve()
        with self._writing() as data:
            for entry in data["projects"]:
                if Path(entry["dir"]) == resolved:
                    data["projects"].remove(entry)
                    group = entry["group"] if isinstance(entry.get("group"), str) else ""
                    return Project(entry["name"], resolved, group)
            return None

    def set_server(self, entry: dict) -> None:
        with self._writing() as data:
            data["server"] = entry

    def restore_server(self, entry: dict, current: Callable[[], bool] = lambda: True,
                       lock_timeout: float = 10.0) -> None:
        """Write `entry` again when the registry holds no server entry (it was lost or removed).

        `current` is checked under the lock, so an exiting server does not write its entry back.
        """
        with self._writing(lock_timeout) as data:
            if data["server"] is None and current():
                data["server"] = entry

    def clear_server(self, pid: int, token: str) -> None:
        """Clear the server entry when it is still the one written by `pid` with `token`."""
        with self._writing() as data:
            current = data["server"]
            if current and current["pid"] == pid and current["token"] == token:
                data["server"] = None


# -- talking to a running server -------------------------------------------

def connect_host(host: str) -> str:
    if host in ("", "0.0.0.0"):
        return "127.0.0.1"
    if host == "::":
        return "::1"
    return host


def base_url(entry: dict) -> str:
    host = connect_host(entry["host"])
    return f"http://{'[' + host + ']' if ':' in host else host}:{entry['port']}/"


def project_path(name: str) -> str:
    """The URL path of a project's page, `/p/<name>/`. `@` stays literal; the server accepts `%40` too."""
    return f"/p/{quote(name, safe='@')}/"


def project_url(entry: dict, name: str) -> str:
    return base_url(entry) + project_path(name)[1:]


def _exchange(entry: dict, method: str, path: str, headers: dict | None) -> tuple[int, object]:
    conn = http.client.HTTPConnection(connect_host(entry["host"]), entry["port"], timeout=_HEALTH_TIMEOUT)
    try:
        conn.request(method, path, body=b"" if method == "POST" else None, headers=headers or {})
        response = conn.getresponse()
        raw = response.read(_MAX_ANSWER)
    finally:
        conn.close()
    try:
        return response.status, json.loads(raw) if raw else None
    except ValueError:
        return response.status, None


def _request(entry: dict, method: str, path: str, headers: dict | None = None) -> tuple[int, object]:
    """One request to a server, bounded in total by _REQUEST_DEADLINE and in size by _MAX_ANSWER.

    The socket timeout bounds each step only; a program that answers a byte at a time could
    otherwise hold the caller. The exchange runs in a daemon thread that is left behind on timeout.
    """
    result: dict = {}

    def run() -> None:
        try:
            result["value"] = _exchange(entry, method, path, headers)
        except BaseException as error:      # handed to the caller below
            result["error"] = error

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(_REQUEST_DEADLINE)
    if worker.is_alive():
        raise TimeoutError(f"no complete answer from {connect_host(entry['host'])}:{entry['port']} "
                           f"within {_REQUEST_DEADLINE:g} seconds")
    if "error" in result:
        raise result["error"]
    return result["value"]


def server_info(entry: dict | None) -> dict | None:
    """The GET /api/server answer when the server of `entry` is live, else None.

    A server is live when it answers with a `tackdown` key and the entry's pid.
    """
    if not entry:
        return None
    try:
        status, data = _request(entry, "GET", "/api/server")
    except (OSError, http.client.HTTPException):
        return None
    live = status == 200 and isinstance(data, dict) and "tackdown" in data and data.get("pid") == entry["pid"]
    return data if live else None


def is_live(entry: dict | None) -> bool:
    return server_info(entry) is not None


def probe(host: str, port: int) -> dict | None:
    """GET /api/server at an address. A tackdown server that has lost its registry entry writes
    it again while answering. Returns the answer when it comes from tackdown, else None."""
    try:
        status, data = _request({"host": host, "port": port}, "GET", "/api/server")
    except (OSError, http.client.HTTPException):
        return None
    return data if status == 200 and isinstance(data, dict) and "tackdown" in data else None


def find_server(registry: Registry, host: str | None = None, port: int | None = None) -> dict | None:
    """The live server entry. When the registry has none, probe the address first, so a running
    server whose entry was lost restores it, then read the registry again.

    `host` and `port` default to DEFAULT_HOST and DEFAULT_PORT, read at call time.
    """
    host = host or DEFAULT_HOST
    port = DEFAULT_PORT if port is None else port
    entry = live_server(registry)
    if entry is not None or port == 0:
        return entry
    if probe(host, port) is None:
        return None
    return live_server(registry)


def live_server(registry: Registry) -> dict | None:
    entry = registry.server()
    return entry if is_live(entry) else None


def stop_server(registry: Registry, timeout: float | None = None, host: str | None = None,
                port: int | None = None) -> dict | None:
    """Stop the live server (see find_server). Returns its entry, or None when none is running."""
    timeout = START_TIMEOUT if timeout is None else timeout
    entry = find_server(registry, host, port)
    if entry is None:
        return None
    try:
        status, data = _request(entry, "POST", "/api/server/stop",
                                {"Content-Type": "application/json", TOKEN_HEADER: entry["token"]})
    except (OSError, http.client.HTTPException) as error:
        raise BoardError(f"cannot reach the server at {base_url(entry)}: {_one_line(error)}") from error
    if status != 200:
        message = data.get("error") if isinstance(data, dict) else None
        raise BoardError(f"the server at {base_url(entry)} refused to stop: {message or status}")
    deadline = time.monotonic() + timeout
    while is_live(entry):
        if time.monotonic() >= deadline:
            raise BoardError(f"the server at {base_url(entry)} is still answering after {timeout:g} seconds")
        time.sleep(0.05)
    return entry


def start_detached(registry: Registry, host: str, port: int, timeout: float | None = None) -> dict:
    """Start a server as a detached process and wait for the health check. Returns the live entry.

    When two starters race, the port bind decides: the losing server exits, and both starters
    pass the health check against the winner.
    """
    timeout = START_TIMEOUT if timeout is None else timeout
    registry.ensure_dir()
    _reap()
    command = [sys.executable, "-m", "tackdown", "serve", "--run-server", "--host", host, "--port", str(port)]
    options: dict = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    env = {**os.environ, STATE_ENV: str(registry.dir.resolve())}
    try:
        fd = os.open(registry.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND | _NOFOLLOW, 0o600)
        with open(fd, "ab") as log:
            child = _spawn(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                           cwd=registry.dir, env=env, close_fds=True, **options)
    except OSError as error:
        raise BoardError(f"cannot start the page server: {error.strerror or error}") from error
    _DETACHED.append(child)
    deadline = time.monotonic() + timeout
    exited = False
    try:
        while True:
            entry = live_server(registry)
            if entry is not None:
                return entry
            if child.poll() is not None and not exited:
                # The child exited: it lost a race (the winner is about to answer), or the port is
                # held, possibly by a running server whose entry was lost; the probe restores it.
                exited = True
                deadline = min(deadline, time.monotonic() + EXIT_GRACE)
                if port and probe(host, port) is not None:
                    continue
            if time.monotonic() >= deadline:
                if child.poll() is not None:
                    raise BoardError(f"the page server exited at start (code {child.returncode}); "
                                     f"see {registry.log}")
                raise BoardError(f"the page server did not answer within {timeout:g} seconds; "
                                 f"see {registry.log}")
            time.sleep(0.1)
    finally:
        _reap()


def _spawn(command: list[str], **options) -> subprocess.Popen:
    return subprocess.Popen(command, **options)


def _reap() -> None:
    """Forget detached children that have exited; poll() collects them so none stays a zombie."""
    _DETACHED[:] = [child for child in _DETACHED if child.poll() is None]


def ensure_server(registry: Registry, board_dir: str | Path, host: str | None = None,
                  port: int | None = None) -> tuple[Project, dict, bool]:
    """Register the board and make sure a server is live, starting a detached one if needed.

    Returns (project, server entry, started).
    """
    host = host or DEFAULT_HOST
    port = DEFAULT_PORT if port is None else port
    project = registry.register(board_dir)
    entry = find_server(registry, host, port)
    if entry is not None:
        return project, entry, False
    return project, start_detached(registry, host, port), True
