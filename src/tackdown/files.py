"""Text formats of card, milestone, board and inbox files."""

import re

from . import frontmatter
from .errors import BoardError
from .links import link_problem
from .model import (MILESTONE_STATES, PRIORITIES, STATES, TYPES,
                    BoardConfig, Card, InboxItem, Milestone, Note)

CARD_ORDER = ("id", "title", "type", "state", "priority", "assignee", "milestone", "parent",
              "labels", "links", "created", "updated")
_CARD_WIDE = ("links",)
BOARD_ORDER = ("name", "prefix", "human", "agents", "default_agent", "commit", "project", "serve", "channel")
# Keys written before the rename to `assignee` (design 21): read, never written. The pair is
# (current key, former key); when a file has both, the current key wins and `check` warns.
CARD_RENAMED = ("assignee", "owner")
BOARD_RENAMED = ("default_agent", "default_owner")
PROJECT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
MILESTONE_ORDER = ("id", "title", "state", "order")

_NOTE_HEADING = re.compile(
    r"### (n\d+) (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (\S+) (note|question|answer|change)(?: (n\d+))?")
_ESCAPE_LINE = re.compile(r"\\*(#|---$)")
_ESCAPED_LINE = re.compile(r"\\+(#|---$)")
_INBOX_LINE = re.compile(r"- (\S+#n\d+) (\S+) (\S+) (batch|-) (.*)")


def normalise_newlines(text: str) -> str:
    """Turn CRLF and bare CR into LF, so every reader and writer sees the same lines."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def escape_text(text: str) -> str:
    text = normalise_newlines(text)
    return "\n".join("\\" + line if _ESCAPE_LINE.match(line) else line for line in text.split("\n"))


def unescape_text(text: str) -> str:
    return "\n".join(line[1:] if _ESCAPED_LINE.match(line) else line for line in text.split("\n"))


def _split_front(text: str, source: str, known: tuple[str, ...],
                 wide: tuple[str, ...] = ()) -> tuple[dict, dict, str]:
    meta, body = frontmatter.parse(text, source, wide)
    extra = {k: v for k, v in meta.items() if k not in known}
    return meta, extra, body


def _renamed(meta: dict, extra: dict, renamed: tuple[str, str]) -> bool:
    """Read the former key as the current one and drop it from `extra`, so a write leaves it out.
    Returns whether both keys were present."""
    current, former = renamed
    if former not in meta:
        return False
    extra.pop(former, None)
    value = meta.pop(former)
    if current in meta:
        return True
    meta[current] = value
    return False


def _unset_none(value: str | None) -> str | None:
    """`none` is not a name (it means "clear" in `edit`); a hand-written `none` reads as unset."""
    return None if value is not None and value.lower() == "none" else value


def renamed_key_conflict(item: object) -> tuple[str, str] | None:
    """(current key, former key) when the file that `item` was read from had both keys."""
    return getattr(item, "_renamed_conflict", None)


def _scalar(meta: dict, key: str, source: str, required: bool = False) -> str | None:
    value = meta.get(key)
    if value is None or value == "":
        if required:
            raise BoardError(f"missing required key '{key}'", source)
        return None
    if isinstance(value, list):
        raise BoardError(f"'{key}' must be a single value, got a list", source)
    return value


def _choice(meta: dict, key: str, accepted: tuple[str, ...], source: str, default: str | None = None) -> str:
    value = _scalar(meta, key, source, required=default is None)
    if value is None:
        return default
    if value not in accepted:
        raise BoardError(f"invalid {key} '{value}': use {', '.join(accepted)}", source)
    return value


def _list(meta: dict, key: str, source: str) -> list[str]:
    value = meta.get(key, [])
    if isinstance(value, str):
        return [value] if value else []
    return list(value)


def _links(text: str, meta: dict, source: str) -> list[str]:
    """The `links` list; an invalid entry is an error naming the file and the `links` line."""
    links = _list(meta, "links", source)
    for value in links:
        problem = link_problem(value)
        if problem:
            lines = normalise_newlines(text).split("\n")
            line = next((n for n, l in enumerate(lines, start=1) if l.startswith("links:")), None)
            raise BoardError(f"invalid link {value!r}: {problem}", source, line)
    return links


def _strip_blank(text: str) -> str:
    return text.strip("\n")


def parse_card(text: str, source: str) -> Card:
    meta, extra, rest = _split_front(text, source, CARD_ORDER, _CARD_WIDE)
    both = _renamed(meta, extra, CARD_RENAMED)
    card = Card(
        id=_scalar(meta, "id", source, required=True),
        title=_scalar(meta, "title", source, required=True),
        type=_choice(meta, "type", TYPES, source),
        state=_choice(meta, "state", STATES, source),
        priority=_choice(meta, "priority", PRIORITIES, source, default="normal"),
        assignee=_unset_none(_scalar(meta, "assignee", source)),
        milestone=_scalar(meta, "milestone", source),
        parent=_scalar(meta, "parent", source),
        labels=_list(meta, "labels", source),
        links=_links(text, meta, source),
        created=_scalar(meta, "created", source) or "",
        updated=_scalar(meta, "updated", source) or "",
        extra=extra,
    )
    description, next_lines, note_lines = [], [], None
    notes_first_line = 0
    offset = len(text.replace("\r\n", "\n").split("\n")) - len(rest.split("\n"))
    target = description
    for index, line in enumerate(rest.split("\n")):
        if note_lines is None and line == "## Notes":
            note_lines = []
            notes_first_line = offset + index + 2
            target = note_lines
        elif note_lines is None and line == "## Next" and target is description:
            target = next_lines
        else:
            target.append(line)
    card.body = unescape_text(_strip_blank("\n".join(description)))
    card.next = unescape_text(_strip_blank("\n".join(next_lines)))
    card.notes = _parse_notes(note_lines or [], source, notes_first_line)
    if both:
        card._renamed_conflict = CARD_RENAMED
    return card


def _parse_notes(lines: list[str], source: str, first_line: int) -> list[Note]:
    notes: list[Note] = []
    pending: list[str] = []
    current: Note | None = None

    def close() -> None:
        if current is not None:
            current.text = unescape_text(_strip_blank("\n".join(pending)))

    for number, line in enumerate(lines, start=first_line):
        if line.startswith("###"):
            match = _NOTE_HEADING.fullmatch(line)
            if not match:
                raise BoardError(f"invalid note heading {line!r}", source, number)
            close()
            current = Note(match[1], match[2], match[3], match[4], match[5], "")
            notes.append(current)
            pending = []
        elif current is None:
            if line.strip():
                raise BoardError(f"text before the first note heading: {line!r}", source, number)
        else:
            pending.append(line)
    close()
    return notes


def emit_card(card: Card) -> str:
    meta = {
        "id": card.id, "title": card.title, "type": card.type, "state": card.state,
        "priority": card.priority, "assignee": card.assignee, "milestone": card.milestone,
        "parent": card.parent, "labels": card.labels, "links": card.links, "created": card.created,
        "updated": card.updated, **card.extra,
    }
    parts = []
    if card.body:
        parts.append(escape_text(card.body))
    if card.next:
        parts.append("## Next\n\n" + escape_text(card.next))
    if card.notes:
        rendered = []
        for n in card.notes:
            heading = f"### {n.id} {n.time} {n.author} {n.kind}" + (f" {n.ref}" if n.ref else "")
            rendered.append(heading + "\n" + escape_text(n.text))
        parts.append("## Notes\n\n" + "\n\n".join(rendered))
    body = "\n\n".join(parts) + "\n" if parts else ""
    return frontmatter.emit(meta, body, CARD_ORDER, quoted=("title",), wide=_CARD_WIDE)


def _free_text(rest: str) -> str:
    return rest.rstrip("\n")


def parse_milestone(text: str, source: str) -> Milestone:
    meta, extra, rest = _split_front(text, source, MILESTONE_ORDER)
    order = _scalar(meta, "order", source, required=True)
    try:
        order_value = int(order)
    except ValueError:
        raise BoardError(f"invalid order '{order}': use an integer", source) from None
    return Milestone(
        id=_scalar(meta, "id", source, required=True),
        title=_scalar(meta, "title", source, required=True),
        state=_choice(meta, "state", MILESTONE_STATES, source),
        order=order_value,
        body=_free_text(rest),
        extra=extra,
    )


def emit_milestone(m: Milestone) -> str:
    meta = {"id": m.id, "title": m.title, "state": m.state, "order": str(m.order), **m.extra}
    body = normalise_newlines(m.body)
    return frontmatter.emit(meta, body + "\n" if body else "", MILESTONE_ORDER, quoted=("title",))


def parse_board(text: str, source: str) -> BoardConfig:
    meta, extra, rest = _split_front(text, source, BOARD_ORDER)
    both = _renamed(meta, extra, BOARD_RENAMED)
    config = BoardConfig(
        name=_scalar(meta, "name", source, required=True),
        prefix=_scalar(meta, "prefix", source, required=True),
        human=_scalar(meta, "human", source, required=True),
        agents=_list(meta, "agents", source),
        default_agent=_scalar(meta, "default_agent", source),
        commit=_choice(meta, "commit", ("off", "auto"), source, default="off"),
        summary=_free_text(rest),
        extra=extra,
        project=_project(meta, source),
        serve=_optional_choice(meta, "serve", ("off", "auto"), source),
        channel=_optional_choice(meta, "channel", ("off", "on"), source),
    )
    if both:
        config._renamed_conflict = BOARD_RENAMED
    return config


def _optional_choice(meta: dict, key: str, accepted: tuple[str, ...], source: str) -> str | None:
    """A key that is kept as absent when it is not in the file, so a write does not add it."""
    if _scalar(meta, key, source) is None:
        return None
    return _choice(meta, key, accepted, source)


def _project(meta: dict, source: str) -> str | None:
    value = _scalar(meta, "project", source)
    if value is not None and not PROJECT_NAME.fullmatch(value):
        raise BoardError(f"invalid project '{value}': use 1 to 40 characters from a-z 0-9 . _ -, "
                         "starting with a letter or digit", source)
    return value


def emit_board(cfg: BoardConfig) -> str:
    meta = {"name": cfg.name, "prefix": cfg.prefix, "human": cfg.human, "agents": cfg.agents,
            "default_agent": cfg.default_agent, "commit": cfg.commit,
            "project": cfg.project, "serve": cfg.serve, "channel": cfg.channel, **cfg.extra}
    return frontmatter.emit(meta, cfg.summary + "\n" if cfg.summary else "", BOARD_ORDER, quoted=("name",),
                            keep_empty=("agents",))


def parse_inbox(text: str, source: str) -> list[InboxItem]:
    items = []
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        if not line.strip():
            continue
        match = _INBOX_LINE.fullmatch(line)
        if not match:
            raise BoardError(f"invalid inbox line {line!r}", source, number)
        items.append(InboxItem(match[1], match[2], match[3], match[4] == "batch", match[5]))
    return items


def emit_inbox(items: list[InboxItem]) -> str:
    return "".join(
        f"- {i.id} {i.time} {i.sender} {'batch' if i.batch else '-'} {i.summary}\n" for i in items)
