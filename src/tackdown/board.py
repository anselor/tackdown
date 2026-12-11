"""The Board API shared by the command line, the MCP server and the web server."""

from __future__ import annotations

import difflib
import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import files, gitcommit, views
from .errors import BadRequest, BoardError, NotFound
from .links import is_url, link_problem, repo_root
from .mentions import find_mentions, near_misses
from .model import (MILESTONE_STATES, PRIORITIES, STATES, TYPES, BoardConfig, Card, InboxItem,
                    Milestone, Note)
from .store import _PREFIX, GITIGNORE_LINES, Store, find_board_dir, name_problem

_CLEAR = object()
_LABEL = re.compile(r"[a-z0-9][a-z0-9_-]*")
_NOTE_KINDS_WRITABLE = ("note", "question", "answer")
_EDIT_FIELDS = "state, title, priority, assignee, milestone, parent, labels, links, next, body, note"

_SUMMARY_LENGTH = 100
_POLL_SECONDS = 0.5
JOIN_TIMEOUT = 2.0

_PRIORITY_RANK = {name: rank for rank, name in enumerate(reversed(PRIORITIES))}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sort_key(card: Card) -> tuple[int, str, int]:
    prefix, number = card.id.rsplit("-", 1)
    return (_PRIORITY_RANK.get(card.priority, len(PRIORITIES)), prefix, int(number))


@dataclass
class Result:
    card: Card
    warnings: list[str]
    note: Note | None = None


@dataclass
class AckResult:
    removed: list[str]
    missing: list[str]
    warnings: list[str] = field(default_factory=list)


@dataclass
class MilestoneResult:
    milestone: Milestone
    warnings: list[str] = field(default_factory=list)


@dataclass
class Progress:
    counts: dict[str, int]
    total: int
    percent: int


@dataclass
class MilestoneStatus:
    milestone: Milestone
    progress: Progress
    epics: list[tuple[Card, Progress]]


@dataclass
class Status:
    summary: str
    counts: dict[str, int]
    milestones: list[MilestoneStatus]
    inbox: list[InboxItem] | None
    problems: list[str]
    no_milestone: list[tuple[Card, Progress]] = field(default_factory=list)
    you: str | None = None                          # the caller's stored name (design 20.8)


@dataclass
class CardPage:
    cards: list[Card]
    total: int
    offset: int
    problems: list[str] = field(default_factory=list)


@dataclass
class Problem:
    level: str
    path: str
    message: str


def _problem_message(error: BoardError) -> str:
    return f"line {error.line}: {error.message}" if error.line is not None else error.message


def percent_done(counts: dict[str, int]) -> int:
    total = sum(counts.values())
    return round(100 * counts.get("done", 0) / total) if total else 0


def _progress(cards: Iterable[Card]) -> Progress:
    counts = dict.fromkeys(STATES, 0)
    for card in cards:
        counts[card.state] += 1
    return Progress(counts, sum(counts.values()), percent_done(counts))


def _check_renamed(item: object, path: str, add: Callable[[str, str, str], None]) -> None:
    pair = files.renamed_key_conflict(item)
    if pair is not None:
        current, former = pair
        add("warning", path, f"both {current} and {former} are set: {current} is used, "
                             f"{former} is dropped on the next write")


def addressees(config: BoardConfig, card: Card, note: Note, *, new_assignee: str | None = None,
               previous_assignee: str | None = None, was_active: bool = False) -> list[str]:
    """The names that get an inbox item for `note` on `card` (the card as written); never its author.

    1. every valid @mention in the text;
    2. the author of the question, when the note is an answer;
    3. `new_assignee`, when an edit changes the assignee, and `previous_assignee` when `was_active`;
    4. the card's assignee, when the card is active now or `was_active` before the write.
    When these reach nobody: anything the human wrote goes to the card's assignee in any state,
    else to the default agent (design 20.5); a question an agent wrote goes to the human. Any
    other note that reaches nobody has no addressee.
    """
    candidates = list(find_mentions(note.text, config.names))
    if note.kind == "answer":
        asked = next((n for n in card.notes if n.id == note.ref and n.kind == "question"), None)
        if asked is not None:
            candidates.append(asked.author)
    if new_assignee:
        candidates.append(new_assignee)
    if previous_assignee and was_active:
        candidates.append(previous_assignee)
    if card.assignee and (card.state == "active" or was_active):
        candidates.append(card.assignee)
    found: list[str] = []
    for name in candidates:
        if name != note.author and name not in found:
            found.append(name)
    if not found and (note.author == config.human or note.kind == "question"):
        if note.author != config.human:
            fallback = [config.human]
        else:
            fallback = [card.assignee, config.effective_default_agent]
        chosen = next((name for name in fallback if name and name != note.author), None)
        if chosen is not None:
            found.append(chosen)
    return found


@dataclass
class Route:
    """One note to route: the card as written, and what the write changed."""
    card: Card
    note: Note
    batch: bool = False
    new_assignee: str | None = None
    previous_assignee: str | None = None
    was_active: bool = False


class Board:
    def __init__(self, root: Path | str, *, clock: Callable[[], str] | None = None):
        self.store = Store(Path(root))
        self._clock = clock or _utc_now

    @classmethod
    def find(cls, dir: str | Path | None = None) -> Board:
        return cls(find_board_dir(dir))

    # -- validation helpers ----------------------------------------------

    @staticmethod
    def _nearest(value: str, known: Sequence[str]) -> str:
        near = difflib.get_close_matches(value, known, n=3, cutoff=0.5)
        return f"; nearest: {', '.join(near)}" if near else ""

    @staticmethod
    def _choice(value: str, label: str, accepted: Sequence[str]) -> str:
        for item in accepted:
            if item.lower() == str(value).lower():
                return item
        raise BadRequest(f"invalid {label} {value!r}: use one of {', '.join(accepted)}")

    def _assignee_name(self, value: str, config: BoardConfig) -> str:
        return self._choice(value, "assignee", config.names)

    def _actor(self, actor: str, config: BoardConfig) -> tuple[str, bool]:
        """The stored name of `actor` and whether it is new. A new valid name is appended to
        `config.agents` in memory only; `_save_join` writes it (design 20.2)."""
        value = str(actor).strip()
        for name in config.names:
            if name.lower() == value.lower():
                return name, False
        value = value.lower()
        problem = name_problem(value)
        if problem:
            raise BadRequest(f"invalid name {actor!r}: {problem}")
        config.agents.append(value)
        return value, True

    def _save_join(self, config: BoardConfig, name: str) -> list[str]:
        """Inside the board lock: write board.md with the new agent; with `commit: auto`, commit
        board.md alone. Returns the commit warning, if any."""
        self.store.write_config(config)
        if config.commit != "auto":
            return []
        warning = gitcommit.commit_board(self.store.root, f"tackdown: agent {name} joined",
                                         self.store.refresh_lock, only=("board.md",))
        return [warning] if warning else []

    def _join(self, actor: str) -> str:
        """The stored name of `actor` for an operation that only reads. A new valid name is added under
        the board lock, waiting at most JOIN_TIMEOUT; when the board cannot be written the name is used
        unregistered and the next operation tries again."""
        name, new = self._actor(actor, self.store.read_config())
        if not new:
            return name
        try:
            with self.store.lock(timeout=JOIN_TIMEOUT):
                config = self.store.read_config()
                name, new = self._actor(actor, config)
                if new:
                    self._save_join(config, name)
        except (BoardError, OSError):
            pass
        return name

    def _milestone_id(self, value: str) -> str:
        ids = self.store.milestone_ids()
        for item in ids:
            if item.lower() == str(value).lower():
                return item
        raise NotFound(f"no milestone {value!r}: use one of {', '.join(ids) or '(none defined)'}")

    def _card_id(self, value: str, known: Sequence[str] | None = None) -> str:
        ids = list(known) if known is not None else self.store.card_ids()
        canonical = str(value).upper()
        if canonical in ids:
            return canonical
        raise NotFound(f"no card {canonical}{self._nearest(canonical, ids)}")

    # -- reads -----------------------------------------------------------

    def show(self, card_id: str) -> Card:
        return self.store.read_card(card_id)

    def needs_human(self, card: Card, config: BoardConfig | None = None) -> bool:
        if config is None:
            config = self.store.read_config()
        return any(config.human in addressees(config, card, question)
                   for question in card.open_questions())

    def status(self, actor: str | None = None, *, config: BoardConfig | None = None,
               loaded: tuple[list[Card], list[BoardError]] | None = None) -> Status:
        if actor is not None:
            actor = self._join(actor)
        if config is None:
            config = self.store.read_config()
        cards, errors = loaded if loaded is not None else self.store.read_cards()
        work = [c for c in cards if c.type != "epic"]
        milestones = []
        problems = [str(error) for error in errors]
        loaded = []
        for milestone_id in self.store.milestone_ids():
            try:
                loaded.append(self.store.read_milestone(milestone_id))
            except BoardError as error:
                problems.append(str(error))
        loaded.sort(key=lambda m: (m.order, m.id))
        for milestone in loaded:
            epics = [(c, _progress(k for k in work if k.parent == c.id))
                     for c in cards if c.type == "epic" and c.milestone == milestone.id]
            milestones.append(MilestoneStatus(
                milestone, _progress(c for c in work if c.milestone == milestone.id), epics))
        no_milestone = [(c, _progress(k for k in work if k.parent == c.id))
                        for c in cards if c.type == "epic" and c.milestone is None]
        inbox = None
        if actor is not None:
            try:
                inbox = self.store.read_inbox(actor)
            except BoardError as error:
                problems.append(str(error))
                inbox = []
        return Status(config.summary, _progress(work).counts, milestones, inbox, problems, no_milestone,
                      actor)

    def list(self, *, state: str | None = None, type: str | None = None, assignee: str | None = None,
             milestone: str | None = None, parent: str | None = None, label: str | None = None,
             mine: bool = False, offset: int = 0, count: int = 30, actor: str | None = None) -> CardPage:
        if count < 1:
            raise BadRequest(f"invalid count {count}: must be at least 1")
        if offset < 0:
            raise BadRequest(f"invalid offset {offset}: must be at least 0")
        if mine:
            if actor is None:
                raise BadRequest("mine needs an actor: pass --as NAME")
            if assignee is not None and assignee.lower() != actor.lower():
                raise BadRequest("mine and assignee conflict: use one or the other")
            assignee = None
        config = self.store.read_config()
        if state is not None:
            state = self._choice(state, "state", STATES)
        if type is not None:
            type = self._choice(type, "type", TYPES)
        if assignee is not None:
            assignee = self._assignee_name(assignee, config)
        if milestone is not None:
            milestone = self._milestone_id(milestone)
        if parent is not None:
            parent = self._card_id(parent)
        if mine:
            assignee = self._join(actor)
        cards, errors = self.store.read_cards()
        selected = []
        for card in cards:
            if state is None and card.state == "done":
                continue
            if type is None and card.type == "epic":
                continue
            if (state and card.state != state) or (type and card.type != type):
                continue
            if (assignee and card.assignee != assignee) or (milestone and card.milestone != milestone):
                continue
            if parent and card.parent != parent:
                continue
            if label and label.lower() not in (item.lower() for item in card.labels):
                continue
            selected.append(card)
        selected.sort(key=_sort_key)
        return CardPage(selected[offset:offset + count], len(selected), offset,
                        [str(error) for error in errors])

    def check(self) -> list[Problem]:
        problems: list[Problem] = []

        def add(level: str, path: str, message: str) -> None:
            problems.append(Problem(level, path, message))

        config = self.store.read_config()
        self._check_config(config, add)
        self._check_gitignore(add)
        cards, errors = self.store.read_cards()
        for error in errors:
            add("error", error.path or "", _problem_message(error))
        try:
            milestone_ids = {m.id for m in self.store.read_milestones()}
        except BoardError as error:
            milestone_ids = set(self.store.milestone_ids())
            add("error", error.path or "milestones", _problem_message(error))
        by_id = {c.id: c for c in cards}
        root = repo_root(self.store.root)
        for card in cards:
            path = f"cards/{card.id}.md"
            _check_renamed(card, path, add)
            for link in card.links:
                if not is_url(link) and not (root / link).exists():
                    add("warning", path, f"link {link} does not exist in the repository")
            if card.assignee is not None and card.assignee not in config.names:
                add("error", path, f"assignee {card.assignee!r} is not a known name: {', '.join(config.names)}")
            if card.milestone is not None and card.milestone not in milestone_ids:
                add("error", path, f"milestone {card.milestone!r} does not exist")
            if card.parent is not None:
                parent = by_id.get(card.parent)
                if parent is None:
                    add("error", path, f"parent {card.parent} does not exist")
                elif parent.type != "epic":
                    add("error", path, f"parent {card.parent} is not an epic")
                elif card.type == "epic":
                    add("error", path, "an epic cannot have a parent")
            seen_notes: set[str] = set()
            for note in card.notes:
                if note.id in seen_notes:
                    add("error", path, f"duplicate note id {note.id}")
                seen_notes.add(note.id)
            questions = {n.id for n in card.notes if n.kind == "question"}
            for note in card.notes:
                if note.kind == "answer" and note.ref not in questions:
                    add("error", path, f"answer {note.id} refers to {note.ref!r}, which is not a question in this card")
            if card.type == "epic" and card.state == "done":
                open_children = [c.id for c in cards if c.parent == card.id and c.state != "done"]
                if open_children:
                    add("warning", path, f"epic is done but has unfinished cards: {', '.join(open_children)}")
        self._check_inbox(config, by_id, add)
        self._check_idle_agents(config, cards, add)
        for message in views.problems(self):
            add("error", views.FILE, message)
        return problems

    @staticmethod
    def _check_config(config: BoardConfig, add: Callable[[str, str, str], None]) -> None:
        if not _PREFIX.fullmatch(config.prefix):
            add("error", "board.md", f"prefix {config.prefix!r}: use uppercase letters and digits, starting with a letter")
        seen: set[str] = set()
        for name in config.names:
            problem = name_problem(name)
            if problem:
                add("error", "board.md", f"name {name!r}: {problem}")
            if name in seen:
                add("error", "board.md", f"name {name!r} more than once: names must be unique")
            seen.add(name)
        _check_renamed(config, "board.md", add)
        if config.default_agent is not None and config.default_agent not in config.agents:
            add("error", "board.md", f"default_agent {config.default_agent!r} is not one of the agents: "
                                     f"{', '.join(config.agents) or '(none)'}")

    def _check_idle_agents(self, config: BoardConfig, cards: list[Card],
                           add: Callable[[str, str, str], None]) -> None:
        active = {c.assignee for c in cards} | {n.author for c in cards for n in c.notes}
        for agent in config.agents:
            if agent in active or name_problem(agent):
                continue
            try:
                if self.store.read_inbox(agent):
                    continue
            except BoardError:
                continue                                    # reported by _check_inbox
            add("warning", "board.md", f"agent {agent} has no assigned card, has written no note and has no inbox items")

    def _check_gitignore(self, add: Callable[[str, str, str], None]) -> None:
        path = self.store.root / ".gitignore"
        if not path.is_file():
            return
        try:
            present = set(self.store._read_text(path).split("\n"))
        except (BoardError, OSError):
            present = set()
        missing = [line for line in GITIGNORE_LINES if line not in present]
        if missing:
            add("warning", ".gitignore", f"add these lines so lock, queue and temporary files are not committed: {', '.join(missing)}")

    def _check_inbox(self, config: BoardConfig, by_id: dict[str, Card],
                     add: Callable[[str, str, str], None]) -> None:
        for path in sorted((self.store.root / "inbox").glob("*.md")):
            rel = f"inbox/{path.name}"
            if path.stem != path.stem.lower():
                add("error", rel, "inbox file names are lowercase")
                continue
            if path.stem not in config.names:
                add("error", rel, f"inbox for unknown name {path.stem!r}: {', '.join(config.names)}")
                continue
            try:
                items = self.store.read_inbox(path.stem)
            except BoardError as error:
                add("error", rel, _problem_message(error))
                continue
            for item in items:
                card = by_id.get(item.card)
                if card is None or item.note not in {n.id for n in card.notes}:
                    add("error", rel, f"inbox item {item.id} refers to a card or note that does not exist")

    # -- writes ----------------------------------------------------------

    def _after_write(self, message: str) -> str | None:
        if self.store.read_config().commit != "auto":
            return None
        return gitcommit.commit_board(self.store.root, message, self.store.refresh_lock)

    def _finish(self, result: Result, message: str) -> Result:
        warning = self._after_write(message)
        if warning:
            result.warnings.append(warning)
        return result

    @staticmethod
    def _mention_warnings(text: str, config: BoardConfig) -> list[str]:
        seen: list[str] = []
        warnings = []
        for word, name in near_misses(text, config.names):
            if word not in seen:
                seen.append(word)
                warnings.append(f"@{word} is not a known name; did you mean @{name}?")
        return warnings

    @staticmethod
    def _cleared(value: str) -> bool:
        return value.strip().lower() == "none"

    @staticmethod
    def _required_text(value: str, label: str) -> str:
        value = files.normalise_newlines(value).strip()
        if not value:
            raise BadRequest(f"{label} must not be empty")
        return value

    @staticmethod
    def _text(value: str) -> str:
        return files.normalise_newlines(value)

    @staticmethod
    def _title(value: str) -> str:
        title = " ".join(value.split())
        if not title:
            raise BadRequest("title must not be empty")
        return title

    def _parent_id(self, value: str, card_type: str, cards: dict[str, Card], own_id: str | None) -> str:
        if card_type == "epic":
            raise BadRequest("an epic cannot have a parent")
        parent = self._card_id(value, list(cards))
        if parent == own_id or cards[parent].type != "epic":
            raise BadRequest(f"parent {parent} is not an epic: a parent must be an epic card")
        return parent

    @staticmethod
    def _labels(values: list[str]) -> list[str]:
        labels = [str(v).lower() for v in values]
        for label in labels:
            if not _LABEL.fullmatch(label):
                raise BadRequest(f"invalid labels {label!r}: use lowercase letters, digits, '_' and '-'")
            if label == "none":
                raise BadRequest("invalid label 'none': it means clear; pass none alone to clear the labels")
        return labels

    def _links(self, values: list[str]) -> tuple[list[str], list[str]]:
        """Validate link values; return them without repeats, and a warning per missing path."""
        result: list[str] = []
        for value in values:
            value = str(value).strip()
            problem = link_problem(value)
            if problem:
                raise BadRequest(f"invalid link {value!r}: {problem}")
            if value not in result:
                result.append(value)
        root = repo_root(self.store.root)
        warnings = [f"link {v} does not exist in the repository"
                    for v in result if not is_url(v) and not (root / v).exists()]
        return result, warnings

    # -- inbox routing ---------------------------------------------------

    @staticmethod
    def _summary(note: Note) -> str:
        lines = note.text.strip().splitlines()
        return f"{note.kind}: {lines[0].strip()[:_SUMMARY_LENGTH] if lines else ''}"

    def _plan_routes(self, config: BoardConfig, routes: Iterable[Route]) -> dict[str, list[InboxItem]]:
        """Read every affected inbox and return the new contents of the ones that change.

        Nothing is written here, so an unreadable inbox stops the operation before any file changes.
        """
        inboxes: dict[str, list[InboxItem]] = {}
        changed: list[str] = []

        def held(name: str) -> list[InboxItem]:
            if name not in inboxes:
                inboxes[name] = self.store.read_inbox(name)
            return inboxes[name]

        def mark(name: str) -> None:
            if name not in changed:
                changed.append(name)

        for route in routes:
            card, note = route.card, route.note
            item_id = f"{card.id}#{note.id}"
            recipients = addressees(config, card, note, new_assignee=route.new_assignee,
                                    previous_assignee=route.previous_assignee, was_active=route.was_active)
            for recipient in recipients:
                items = held(recipient)
                if not any(item.id == item_id for item in items):
                    items.append(InboxItem(item_id, note.time, note.author, route.batch,
                                           self._summary(note)))
                    mark(recipient)
            if note.kind == "answer":
                answered = f"{card.id}#{note.ref}"
                items = held(note.author)
                kept = [item for item in items if item.id != answered]
                if len(kept) != len(items):
                    items[:] = kept
                    mark(note.author)
        return {name: inboxes[name] for name in changed}

    def _write_inboxes(self, updates: dict[str, list[InboxItem]]) -> None:
        for name, items in updates.items():
            self.store.write_inbox(name, items)

    @staticmethod
    def _append_note(card: Card, kind: str, text: str, author: str, time: str,
                     ref: str | None = None) -> Note:
        note = Note(card.next_note_id(), time, author, kind, ref, text)
        card.notes.append(note)
        return note

    def add(self, title: str, type: str = "task", *, body: str = "", milestone: str | None = None,
            parent: str | None = None, priority: str = "normal", assignee: str | None = None,
            prefix: str | None = None, links: list[str] | None = None, actor: str) -> Result:
        with self.store.lock():
            config = self.store.read_config()
            actor, new = self._actor(actor, config)
            title = self._title(title)
            body = self._text(body)
            type = self._choice(type, "type", TYPES)
            priority = self._choice(priority, "priority", PRIORITIES)
            prefix = (prefix or config.prefix).upper()
            if not _PREFIX.fullmatch(prefix):
                raise BadRequest(f"invalid prefix {prefix!r}: use letters and digits, starting with a letter")
            assignee = self._assignee_name(assignee, config) if assignee is not None else None
            milestone = self._milestone_id(milestone) if milestone is not None else None
            links, link_warnings = self._links(links or [])
            cards, _ = self.store.read_cards()
            if parent is not None:
                parent = self._parent_id(parent, type, {c.id: c for c in cards}, None)
            numbers = [int(i.rsplit("-", 1)[1]) for i in self.store.card_ids() if i.rsplit("-", 1)[0] == prefix]
            now = self._clock()
            card = Card(id=f"{prefix}-{max(numbers, default=0) + 1}", title=title, type=type, state="todo",
                        priority=priority, assignee=assignee, milestone=milestone, parent=parent,
                        links=links, created=now, updated=now, body=body)
            joined = self._save_join(config, actor) if new else []
            self.store.write_card(card)
            result = Result(card, joined + link_warnings)
            return self._finish(result, f"tackdown: add {card.id} ({actor})")

    def edit(self, card_id: str, *, state: str | None = None, title: str | None = None,
             priority: str | None = None, assignee: str | None = None, milestone: str | None = None,
             parent: str | None = None, labels: list[str] | None = None, links: list[str] | None = None,
             next: str | None = None, body: str | None = None, note: str | None = None,
             actor: str) -> Result:
        with self.store.lock():
            config = self.store.read_config()
            changes = (state, title, priority, assignee, milestone, parent, labels, links, next, body, note)
            if all(value is None for value in changes):
                raise BadRequest(f"nothing to change: pass at least one of {_EDIT_FIELDS}")
            actor, new = self._actor(actor, config)
            card = self.store.read_card(card_id)
            old_state = card.state
            old_assignee = card.assignee
            if state is not None:
                state = self._choice(state, "state", STATES)
            if state == "blocked" and note is None:
                raise BadRequest("a blocked card needs a note: say what it is waiting on")
            if title is not None:
                title = self._title(title)
            if next is not None:
                next = self._text(next)
            if body is not None:
                body = self._text(body)
            if priority is not None:
                priority = self._choice(priority, "priority", PRIORITIES)
            if note is not None:
                note = self._required_text(note, "note text")
            if assignee is not None:
                assignee = _CLEAR if self._cleared(assignee) else self._assignee_name(assignee, config)
            if milestone is not None:
                milestone = _CLEAR if self._cleared(milestone) else self._milestone_id(milestone)
            if parent is not None:
                if self._cleared(parent):
                    parent = _CLEAR
                else:
                    cards, _ = self.store.read_cards()
                    parent = self._parent_id(parent, card.type, {c.id: c for c in cards}, card.id)
            if labels is not None:
                labels = self._labels(labels)
            link_warnings: list[str] = []
            if links is not None:
                links, link_warnings = self._links(links)
            now = self._clock()
            if state is not None:
                card.state = state
                if state == "active" and assignee is None and card.assignee is None:
                    card.assignee = actor
            if title is not None:
                card.title = title
            if priority is not None:
                card.priority = priority
            if assignee is not None:
                card.assignee = None if assignee is _CLEAR else assignee
            if milestone is not None:
                card.milestone = None if milestone is _CLEAR else milestone
            if parent is not None:
                card.parent = None if parent is _CLEAR else parent
            if labels is not None:
                card.labels = labels
            if links is not None:
                card.links = links
            if next is not None:
                card.next = "" if self._cleared(next) else next
            if body is not None:
                card.body = body
            added = None
            assignee_changed = assignee is not None and card.assignee != old_assignee
            written: list[Note] = []
            if card.state != old_state and card.assignee is not None and card.assignee != actor:
                text = f"state {old_state} -> {card.state}"
                written.append(self._append_note(card, "change", text, actor, now))
            if assignee_changed:
                text = f"assignee {old_assignee or 'none'} -> {card.assignee or 'none'}"
                written.append(self._append_note(card, "change", text, actor, now))
            if note is not None:
                added = self._append_note(card, "note", note, actor, now)
                written.append(added)
            context = {"was_active": old_state == "active"}
            if assignee_changed:
                context.update(new_assignee=card.assignee, previous_assignee=old_assignee)
            card.updated = now
            updates = self._plan_routes(config, [Route(card, n, **context) for n in written])
            joined = self._save_join(config, actor) if new else []
            self.store.write_card(card)
            self._write_inboxes(updates)
            warnings = joined + link_warnings + (self._mention_warnings(note, config) if note else [])
            changed = state is not None and state != old_state
            message = (f"tackdown: {card.id} {old_state} -> {card.state} ({actor})" if changed
                       else f"tackdown: edit {card.id} ({actor})")
            return self._finish(Result(card, warnings, added), message)

    def note(self, card_id: str, text: str, *, kind: str = "note", to: str | None = None,
             actor: str) -> Result:
        with self.store.lock():
            config = self.store.read_config()
            actor, new = self._actor(actor, config)
            kind = self._choice(kind, "kind", _NOTE_KINDS_WRITABLE)
            text = self._required_text(text, "note text")
            card = self.store.read_card(card_id)
            ref = None
            if kind == "answer":
                if to is None:
                    raise BadRequest("an answer needs to: the id of the question it answers")
                ref = to.strip().lower()
                questions = [n.id for n in card.notes if n.kind == "question"]
                if ref not in questions:
                    raise BadRequest(f"no question {ref!r} in {card.id}; questions: {', '.join(questions) or '(none)'}")
                if ref not in (n.id for n in card.open_questions()):
                    raise BadRequest(f"question {ref} is already answered")
            elif to is not None:
                raise BadRequest("to is only valid with kind answer")
            added = self._append_note(card, kind, text, actor, self._clock(), ref)
            card.updated = added.time
            updates = self._plan_routes(config, [Route(card, added)])
            joined = self._save_join(config, actor) if new else []
            self.store.write_card(card)
            self._write_inboxes(updates)
            result = Result(card, joined + self._mention_warnings(text, config), added)
            return self._finish(result, f"tackdown: note on {card.id} ({actor})")

    def ack(self, items: list[str] | str, *, actor: str) -> AckResult:
        with self.store.lock():
            config = self.store.read_config()
            actor, new = self._actor(actor, config)
            held = self.store.read_inbox(actor)
            if isinstance(items, str):
                if items.strip().lower() != "all":
                    raise BadRequest(f"invalid items {items!r}: pass item ids or 'all'")
                wanted = [item.id for item in held]
            else:
                wanted = [str(item).strip() for item in items]
                if not wanted:
                    raise BadRequest("nothing to acknowledge: pass item ids or 'all'")
            by_key = {item.id.lower(): item.id for item in held}
            removed: list[str] = []
            missing: list[str] = []
            for wanted_id in wanted:
                canonical = by_key.get(wanted_id.lower())
                if canonical is None:
                    if wanted_id not in missing:
                        missing.append(wanted_id)
                elif canonical not in removed:
                    removed.append(canonical)
            result = AckResult(removed, missing, self._save_join(config, actor) if new else [])
            if removed:
                self.store.write_inbox(actor, [item for item in held if item.id not in removed])
                warning = self._after_write(f"tackdown: ack {len(removed)} items ({actor})")
                if warning:
                    result.warnings.append(warning)
            return result

    def wait_for_inbox(self, actor: str, seconds: float) -> bool:
        actor = self._join(actor)
        deadline = time.monotonic() + seconds
        while True:
            if self.store.read_inbox(actor):
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(_POLL_SECONDS, remaining))

    def milestone_add(self, id: str, title: str, *, state: str = "planned", order: int | None = None,
                      body: str = "") -> MilestoneResult:
        with self.store.lock():
            if id.strip().lower() == "none":
                raise BadRequest("invalid milestone id 'none': it means clear; choose another id")
            title = self._title(title)
            body = self._text(body)
            state = self._choice(state, "milestone state", MILESTONE_STATES)
            existing = self.store.read_milestones()
            if any(m.id.lower() == id.lower() for m in existing):
                raise BadRequest(f"milestone {id} exists already")
            if order is None:
                order = max((m.order for m in existing), default=0) + 10
            milestone = Milestone(id, title, state, order, body)
            self.store.write_milestone(milestone)
            return self._milestone_result(milestone, f"tackdown: add milestone {id}")

    def milestone_edit(self, id: str, *, title: str | None = None, state: str | None = None,
                       order: int | None = None, body: str | None = None) -> MilestoneResult:
        with self.store.lock():
            if all(value is None for value in (title, state, order, body)):
                raise BadRequest("nothing to change: pass at least one of title, state, order, body")
            milestone = self.store.read_milestone(id)
            if title is not None:
                milestone.title = self._title(title)
            if state is not None:
                milestone.state = self._choice(state, "milestone state", MILESTONE_STATES)
            if order is not None:
                milestone.order = order
            if body is not None:
                milestone.body = self._text(body)
            self.store.write_milestone(milestone)
            return self._milestone_result(milestone, f"tackdown: edit milestone {milestone.id}")

    def _milestone_result(self, milestone: Milestone, message: str) -> MilestoneResult:
        warning = self._after_write(message)
        return MilestoneResult(milestone, [warning] if warning else [])
