"""The board directory on disk: discovery, locking, atomic writes, file access."""

import contextlib
import difflib
import hashlib
import json
import os
import re
import secrets
import subprocess
import time
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from . import files
from .errors import BadRequest, BoardError, NotFound
from .model import BoardConfig, Card, InboxItem, Milestone

BOARD_DIRNAME = "tackdown"
STALE_LOCK_SECONDS = 30
GUARD_STALE_SECONDS = 10
CANNOT_CREATE_TRIES = 3
GITIGNORE_LINES = (".lock*", ".draft.json", "*.tmp-*")
_CARD_ID = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")
_MILESTONE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
NAME_RULE = "use 1 to 40 characters from a-z 0-9 . _ -, starting with a letter or digit"
RESERVED_NAMES = ("none", "all")
_WORD_SPLIT = re.compile(r"[^\w]|_")
DEFAULT_PREFIX = "TD"
_PREFIX = re.compile(r"[A-Z][A-Z0-9]*")


def _is_board(path: Path) -> bool:
    return (path / "board.md").is_file()


def _git_main_board(cwd: Path) -> Path | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    candidate = Path(result.stdout.strip()).parent / BOARD_DIRNAME
    return candidate if _is_board(candidate) else None


def search_board_dir(start: Path) -> Path | None:
    """The search of `find_board_dir` from one directory: git main checkout, then upward. None if no board."""
    start = Path(start)
    main = _git_main_board(start)
    if main is not None:
        return main
    for directory in (start, *start.parents):
        candidate = directory / BOARD_DIRNAME
        if _is_board(candidate):
            return candidate
    return None


def find_board_dir(explicit: str | Path | None = None, cwd: Path | None = None,
                   env: Mapping[str, str] = os.environ) -> Path:
    """Locate the board directory: explicit, TACKDOWN_DIR, git main checkout, upward search."""
    chosen = explicit or env.get("TACKDOWN_DIR")
    if chosen:
        path = Path(chosen)
        if not _is_board(path):
            raise BoardError(f"no board at {path} (board.md not found); run `tackdown init` to create one")
        return path
    start = Path(cwd) if cwd is not None else Path.cwd()
    found = search_board_dir(start)
    if found is not None:
        return found
    raise BoardError(f"no {BOARD_DIRNAME}/board.md found from {start} upward; run `tackdown init` to create a board")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def name_problem(value: str) -> str | None:
    """Why `value` cannot be a person or agent name, or None. Names are stored lower-cased."""
    if not _NAME.fullmatch(value):
        return NAME_RULE
    if value == "none":
        return "it means clear; choose another name"
    if value == "all":
        return "it means every item; choose another name"
    return None


def _check_name(value: str, label: str) -> None:
    problem = name_problem(value)
    if problem:
        raise BadRequest(f"invalid {label} {value!r}: {problem}")


def derive_prefix(name: str) -> str:
    """The card id prefix for a board name (design 20.1): initials of up to four words, or the
    first two characters of a single word, upper-cased; TD when that is not a valid prefix."""
    words = [w for w in _WORD_SPLIT.split(name) if w]
    if len(words) >= 2:
        prefix = "".join(w[0] for w in words[:4])
    else:
        prefix = words[0][:2] if words else ""
    prefix = prefix.upper()
    if len(prefix) < 2 or not _PREFIX.fullmatch(prefix):
        return DEFAULT_PREFIX
    return prefix


def default_board_name(root: Path) -> str:
    """The name of the directory that holds the board directory; the board directory's own name when
    that has none (a board at a filesystem root)."""
    resolved = Path(root).resolve()
    return resolved.parent.name or resolved.name or BOARD_DIRNAME


def init_board(root: Path, *, name: str | None = None, prefix: str | None = None, human: str = "user",
               agents: Sequence[str] = (), default_agent: str | None = None) -> "Store":
    """Create a board. `name` defaults to the name of the directory that holds `root`, `prefix`
    to one derived from the name."""
    root = Path(root)
    if _is_board(root):
        raise BadRequest(f"a board already exists at {root}")
    if name is None:
        name = default_board_name(root)
    if not name.strip():
        raise BadRequest(f"invalid name {name!r}: the board name must not be empty")
    if prefix is None:
        prefix = derive_prefix(name)
    if not _PREFIX.fullmatch(prefix):
        raise BadRequest(f"invalid prefix {prefix!r}: use uppercase letters and digits, starting with a letter")
    _check_name(human, "name")
    for agent in agents:
        _check_name(agent, "name")
    if default_agent is not None and default_agent not in agents:
        raise BadRequest(f"default_agent {default_agent!r} must be one of the agents: "
                         f"{', '.join(agents) or '(none given)'}")
    if len({human, *agents}) != len(agents) + 1:
        raise BadRequest("names must be unique across the human and the agents")
    for sub in ("cards", "milestones", "inbox"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    store = Store(root)
    store._write_text(root / ".gitignore", "".join(f"{line}\n" for line in GITIGNORE_LINES))
    store.write_config(BoardConfig(name=name, prefix=prefix, human=human, agents=list(agents),
                                   default_agent=default_agent))
    return store


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)

    # -- low level -------------------------------------------------------

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _write_text(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
        try:
            with open(temp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            os.replace(temp, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temp.unlink()

    def _read_text(self, path: Path) -> str:
        try:
            with open(path, encoding="utf-8", newline="") as handle:
                return files.normalise_newlines(handle.read())
        except UnicodeDecodeError as exc:
            raise BoardError("file is not valid UTF-8", self._rel(path)) from exc

    def _take_over_stale(self, path: Path) -> bool:
        """Delete `path` if it is still stale, while holding the `.lock.takeover` guard.

        The guard is created with O_EXCL, so one process at a time re-checks the age and
        deletes the lock. If the guard is held, nothing is deleted. A guard older than
        GUARD_STALE_SECONDS belongs to a crashed process and is removed without a guard;
        this is the only unguarded delete.
        """
        guard = path.with_name(".lock.takeover")
        try:
            fd = os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            with contextlib.suppress(OSError):
                if time.time() - guard.stat().st_mtime > GUARD_STALE_SECONDS:
                    guard.unlink()
            return False
        os.close(fd)
        try:
            try:
                if time.time() - path.stat().st_mtime > STALE_LOCK_SECONDS:
                    path.unlink()
                    return True
            except (FileNotFoundError, PermissionError):
                pass
            return False
        finally:
            with contextlib.suppress(OSError):
                guard.unlink()

    @contextlib.contextmanager
    def lock(self, timeout: float = 10.0) -> Iterator[None]:
        """Hold `.lock` for the block. Every attempt is followed by the deadline check and a short
        sleep, whatever went wrong. When the lock file cannot be created and none exists, the
        directory is taken as not writable after CANNOT_CREATE_TRIES attempts."""
        path = self.root / ".lock"
        token = f"{os.getpid()} {secrets.token_hex(8)} {_utc_now()}"
        deadline = time.monotonic() + timeout
        refused = 0
        while True:
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                refused = 0
            except OSError as error:
                if path.exists():
                    refused = 0
                else:
                    refused += 1
                    if refused >= CANNOT_CREATE_TRIES:
                        reason = " ".join(str(error.strerror or error).split())
                        raise BoardError(f"cannot create the board lock: {reason}", ".lock") from None
            try:
                if time.time() - path.stat().st_mtime > STALE_LOCK_SECONDS and self._take_over_stale(path):
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise BoardError("board is locked by another tackdown process")
            time.sleep(0.05)
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(token)
            yield
        finally:
            try:
                if path.read_text() == token:
                    path.unlink()
            except OSError:
                pass

    def refresh_lock(self) -> None:
        """Set the lock's mtime to now, so a long step inside the lock is not taken for a crash."""
        with contextlib.suppress(OSError):
            os.utime(self.root / ".lock")

    def version(self) -> str:
        entries = []
        for path in self.root.rglob("*"):
            if not path.is_file() or path.name.startswith(".lock") or ".tmp-" in path.name:
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            entries.append((self._rel(path), stat.st_mtime_ns, stat.st_size))
        return hashlib.sha1(repr(sorted(entries)).encode()).hexdigest()

    # -- config ----------------------------------------------------------

    def read_config(self) -> BoardConfig:
        path = self.root / "board.md"
        if not path.is_file():
            raise BoardError("board.md not found; run `tackdown init` to create a board", self._rel(path))
        return files.parse_board(self._read_text(path), "board.md")

    def write_config(self, cfg: BoardConfig) -> None:
        self._write_text(self.root / "board.md", files.emit_board(cfg))

    # -- cards -----------------------------------------------------------

    def _card_path(self, card_id: str) -> Path:
        return self.root / "cards" / f"{card_id}.md"

    def card_ids(self) -> list[str]:
        stems = [p.stem for p in (self.root / "cards").glob("*.md") if _CARD_ID.fullmatch(p.stem)]
        return sorted(stems, key=lambda s: (s.rsplit("-", 1)[0], int(s.rsplit("-", 1)[1])))

    def read_card(self, card_id: str) -> Card:
        canonical = card_id.upper()
        if not _CARD_ID.fullmatch(canonical):
            raise BadRequest(f"invalid card id {card_id!r}: expected PREFIX-NUMBER such as TD-12")
        path = self._card_path(canonical)
        if not path.is_file():
            near = difflib.get_close_matches(canonical, self.card_ids(), n=3, cutoff=0.5)
            hint = f"; nearest: {', '.join(near)}" if near else ""
            raise NotFound(f"no card {canonical}{hint}")
        return self._parse_card_file(path)

    def _parse_card_file(self, path: Path) -> Card:
        rel = self._rel(path)
        card = files.parse_card(self._read_text(path), rel)
        if card.id != path.stem:
            raise BoardError(f"file name does not match card id {card.id}", rel)
        return card

    def write_card(self, card: Card) -> None:
        if not _CARD_ID.fullmatch(card.id):
            raise BadRequest(f"invalid card id {card.id!r}: expected PREFIX-NUMBER such as TD-12")
        self._write_text(self._card_path(card.id), files.emit_card(card))

    def read_cards(self) -> tuple[list[Card], list[BoardError]]:
        cards: list[Card] = []
        errors: list[BoardError] = []
        for path in sorted((self.root / "cards").glob("*.md")):
            try:
                if not _CARD_ID.fullmatch(path.stem):
                    raise BoardError("file name is not a card id", self._rel(path))
                cards.append(self._parse_card_file(path))
            except BoardError as exc:
                errors.append(exc if exc.path else BoardError(exc.message, self._rel(path)))
            except OSError as exc:
                errors.append(BoardError(f"cannot read file: {exc.strerror}", self._rel(path)))
        cards.sort(key=lambda c: (c.id.rsplit("-", 1)[0], int(c.id.rsplit("-", 1)[1])))
        return cards, errors

    # -- milestones ------------------------------------------------------

    def _milestone_path(self, milestone_id: str) -> Path:
        return self.root / "milestones" / f"{milestone_id}.md"

    def milestone_ids(self) -> list[str]:
        return sorted(p.stem for p in (self.root / "milestones").glob("*.md")
                      if _MILESTONE_ID.fullmatch(p.stem))

    def read_milestone(self, milestone_id: str) -> Milestone:
        ids = self.milestone_ids()
        match = next((i for i in ids if i.lower() == milestone_id.lower()), None)
        if match is None:
            near = difflib.get_close_matches(milestone_id, ids, n=3, cutoff=0.5)
            hint = f"; nearest: {', '.join(near)}" if near else ""
            raise NotFound(f"no milestone {milestone_id!r}{hint}")
        return self._parse_milestone_file(self._milestone_path(match))

    def _parse_milestone_file(self, path: Path) -> Milestone:
        rel = self._rel(path)
        milestone = files.parse_milestone(self._read_text(path), rel)
        if milestone.id != path.stem:
            raise BoardError(f"file name does not match milestone id {milestone.id}", rel)
        return milestone

    def write_milestone(self, m: Milestone) -> None:
        if not _MILESTONE_ID.fullmatch(m.id):
            raise BadRequest(f"invalid milestone id {m.id!r}: use letters, digits, '.', '_' and '-'")
        self._write_text(self._milestone_path(m.id), files.emit_milestone(m))

    def read_milestones(self) -> list[Milestone]:
        found = [self._parse_milestone_file(self._milestone_path(i)) for i in self.milestone_ids()]
        return sorted(found, key=lambda m: (m.order, m.id))

    # -- inbox and draft -------------------------------------------------

    def _inbox_path(self, name: str) -> Path:
        _check_name(name, "inbox name")
        return self.root / "inbox" / f"{name}.md"

    def read_inbox(self, name: str) -> list[InboxItem]:
        path = self._inbox_path(name)
        if not path.is_file():
            return []
        return files.parse_inbox(self._read_text(path), self._rel(path))

    def write_inbox(self, name: str, items: list[InboxItem]) -> None:
        self._write_text(self._inbox_path(name), files.emit_inbox(items))

    def read_draft(self) -> list[dict]:
        path = self.root / ".draft.json"
        if not path.is_file():
            return []
        try:
            data = json.loads(self._read_text(path))
        except json.JSONDecodeError as exc:
            raise BoardError(f"invalid JSON: {exc.msg}", ".draft.json", exc.lineno) from exc
        if not isinstance(data, list):
            raise BoardError("expected a JSON list", ".draft.json")
        return data

    def write_draft(self, items: list[dict]) -> None:
        self._write_text(self.root / ".draft.json", json.dumps(items, indent=2) + "\n")

    # -- saved views -----------------------------------------------------

    def read_views(self) -> object:
        """The parsed JSON of `views.json`, or [] when it does not exist. Not validated here."""
        path = self.root / "views.json"
        if not path.is_file():
            return []
        try:
            return json.loads(self._read_text(path))
        except json.JSONDecodeError as exc:
            raise BoardError(f"invalid JSON: {exc.msg}", "views.json", exc.lineno) from exc

    def write_views(self, views: list[dict]) -> None:
        text = json.dumps(views, indent=2, ensure_ascii=False) + "\n"
        self._write_text(self.root / "views.json", text)
