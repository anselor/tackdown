"""Plain-text output for the operations."""

from __future__ import annotations

from collections.abc import Collection

from .board import CardPage, Status
from .model import STATES, Card, InboxItem

NOTE_LIMIT = 10
_CONTROLS = {c: " " for c in [*range(0x00, 0x20), 0x7F, *range(0x80, 0xA0)]}


def one_line(text: str) -> str:
    """`text` with every C0 and C1 control character (ESC, CR, LF and tab included) and DEL replaced
    by a space, so it prints as one line and cannot drive the terminal."""
    return text.translate(_CONTROLS)


def _fields(card: Card, full: bool) -> str:
    parts = [f"type={card.type}", f"state={card.state}", f"priority={card.priority}"]
    if full or card.assignee:
        parts.append(f"assignee={card.assignee or 'none'}")
    if full or card.milestone:
        parts.append(f"milestone={card.milestone or 'none'}")
    return " ".join(parts)


def card_line(card: Card, flagged: Collection[str] = ()) -> str:
    line = f"{card.id} {_fields(card, False)} | {one_line(card.title)}"
    return line + " ?" if card.id in flagged else line


def _counts(counts: dict[str, int]) -> str:
    parts = [f"{state} {counts[state]}" for state in STATES if counts.get(state)]
    return ", ".join(parts) or "no cards"


def inbox_item_line(item: InboxItem) -> str:
    """One inbox item on one line, as `status` shows an item that is not part of a batch."""
    return one_line(f"{item.id} from {item.sender}, {item.time} | {item.summary}")


def render_inbox(items: list[InboxItem]) -> str:
    """The inbox part of the `status` text."""
    return "\n".join(_inbox_lines(items) if items else ["Inbox (0): nothing to handle."])


def _inbox_lines(items: list[InboxItem]) -> list[str]:
    lines = [f"Inbox ({len(items)}):"]
    batches: dict[tuple[str, str], list[InboxItem]] = {}
    order: list[tuple[str, str] | InboxItem] = []
    for item in items:
        if item.batch:
            key = (item.sender, item.time)
            if key not in batches:
                batches[key] = []
                order.append(key)
            batches[key].append(item)
        else:
            order.append(item)
    for entry in order:
        if isinstance(entry, InboxItem):
            lines.append(inbox_item_line(entry))
        else:
            lines.append(one_line(f"From {entry[0]}, submitted {entry[1]}:"))
            lines.extend("  " + one_line(f"{item.id} | {item.summary}") for item in batches[entry])
    lines.append("Clear handled items with: ack")
    return lines


def render_status(status: Status) -> str:
    lines = [] if status.you is None else [f"You are {one_line(status.you)}."]
    if status.summary:
        lines.append(status.summary)
    lines.append(f"Cards: {_counts(status.counts)}")
    for entry in status.milestones:
        m, p = entry.milestone, entry.progress
        lines.append(f"Milestone {m.id} ({m.state}) {p.percent}% of {p.total}: {_counts(p.counts)}")
        for epic, progress in entry.epics:
            lines.append(f"  Epic {epic.id} {one_line(epic.title)}: {progress.percent}% of {progress.total}")
    if status.no_milestone:
        lines.append("No milestone")
        for epic, progress in status.no_milestone:
            lines.append(f"  Epic {epic.id} {one_line(epic.title)}: {progress.percent}% of {progress.total}")
    if status.problems:
        lines.append(f"Problems ({len(status.problems)}):")
        lines.extend(f"  {problem}" for problem in status.problems)
    if status.inbox is not None:
        lines.append(render_inbox(status.inbox))
    else:
        lines.append("No identity given, so your inbox is not shown.")
    return "\n".join(lines)


def render_list(page: CardPage, flagged: Collection[str] = ()) -> str:
    lines = _list_lines(page, flagged)
    if page.problems:
        lines.append(f"Problems ({len(page.problems)}):")
        lines.extend(f"  {problem}" for problem in page.problems)
    return "\n".join(lines)


def _list_lines(page: CardPage, flagged: Collection[str]) -> list[str]:
    if not page.cards:
        if page.total:
            return [f"0 of {page.total} shown (offset {page.offset}). No more."]
        return ["No cards match."]
    lines = [card_line(card, flagged) for card in page.cards]
    end = page.offset + len(page.cards)
    if page.offset == 0 and end >= page.total:
        lines.append(f"{page.total} of {page.total} shown.")
    elif end < page.total:
        shown = f"{len(page.cards)} of {page.total} shown"
        if page.offset:
            shown += f" (offset {page.offset})"
        lines.append(f"{shown}. Next page: offset={end}")
    else:
        lines.append(f"{len(page.cards)} of {page.total} shown (offset {page.offset}). No more.")
    return lines


def render_card(card: Card, all_notes: bool = False, flagged: Collection[str] = ()) -> str:
    head = f"{card.id} | {one_line(card.title)}"
    lines = [head + " ?" if card.id in flagged else head, _fields(card, True),
             f"parent={card.parent or 'none'} labels={','.join(card.labels) or 'none'} "
             f"updated={card.updated or 'none'}"]
    if card.links:
        lines.append(f"Links: {', '.join(card.links)}")
    if card.body:
        lines += ["", card.body.strip()]
    if card.next:
        lines += ["", f"Next: {card.next.strip()}"]
    if card.notes:
        open_ids = {n.id for n in card.open_questions()}
        recent = {n.id for n in card.notes[-NOTE_LIMIT:]}
        shown = card.notes if all_notes else [n for n in card.notes if n.id in recent or n.id in open_ids]
        lines += ["", "Notes:"]
        if len(shown) < len(card.notes):
            lines.append(f"{len(card.notes) - len(shown)} earlier notes not shown (all=yes)")
        for note in shown:
            head = f"{note.id} {note.time} {note.author} {note.kind}"
            if note.ref:
                head += f" to {note.ref}"
            if note.id in open_ids:
                head += " OPEN QUESTION"
            text = note.text.strip().replace("\n", "\n  ")
            lines.append(f"{head}: {text}")
    return "\n".join(lines)
