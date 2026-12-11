"""Dataclasses for cards, milestones, board configuration and inbox items."""

import warnings
from dataclasses import dataclass, field

TYPES = ("epic", "feature", "bug", "task")
STATES = ("todo", "active", "blocked", "verify", "done")
PRIORITIES = ("low", "normal", "high", "urgent")
MILESTONE_STATES = ("planned", "active", "released")
NOTE_KINDS = ("note", "question", "answer", "change")


@dataclass
class BoardConfig:
    name: str
    prefix: str
    human: str
    agents: list[str] = field(default_factory=list)
    default_agent: str | None = None  # None: not set in board.md, and not written
    commit: str = "off"
    summary: str = ""
    extra: dict = field(default_factory=dict)
    project: str | None = None      # None: not set in board.md, and not written
    serve: str | None = None        # "off" or "auto"; None: not set (auto)
    channel: str | None = None      # "off" or "on"; None: not set (off)

    @property
    def names(self) -> list[str]:
        return [self.human] + list(self.agents)

    @property
    def effective_default_agent(self) -> str | None:
        """The default agent of design 20.4: `default_agent` when set, else the first agent, else None."""
        return self.default_agent or (self.agents[0] if self.agents else None)


@dataclass
class Milestone:
    id: str
    title: str
    state: str
    order: int
    body: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class Note:
    id: str
    time: str
    author: str
    kind: str
    ref: str | None
    text: str


@dataclass
class Card:
    id: str
    title: str
    type: str
    state: str
    priority: str = "normal"
    assignee: str | None = None
    milestone: str | None = None
    parent: str | None = None
    labels: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    created: str = ""
    updated: str = ""
    body: str = ""
    next: str = ""
    notes: list[Note] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def owner(self) -> str | None:
        """Deprecated: the former name of `assignee`. Read-only."""
        warnings.warn("Card.owner is deprecated: use Card.assignee", DeprecationWarning, stacklevel=2)
        return self.assignee

    @property
    def summary(self) -> str:
        return self.body.split("\n\n", 1)[0]

    def open_questions(self) -> list[Note]:
        answered = {n.ref for n in self.notes if n.kind == "answer"}
        return [n for n in self.notes if n.kind == "question" and n.id not in answered]

    def next_note_id(self) -> str:
        highest = max((int(n.id[1:]) for n in self.notes), default=0)
        return f"n{highest + 1}"


@dataclass
class InboxItem:
    id: str
    time: str
    sender: str
    batch: bool
    summary: str

    @property
    def card(self) -> str:
        return self.id.split("#", 1)[0]

    @property
    def note(self) -> str:
        return self.id.split("#", 1)[1]
