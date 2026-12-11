"""The seven agent operations as one table, and the single entry point that runs them."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass

from .board import Board, Result
from .errors import BadRequest
from .model import NOTE_KINDS, PRIORITIES, STATES, TYPES
from .render import card_line, render_card, render_list, render_status

_YES_NO = ("yes", "no")
_WRITABLE_KINDS = tuple(k for k in NOTE_KINDS if k != "change")


@dataclass(frozen=True)
class Param:
    name: str
    help: str
    choices: tuple[str, ...] | None = None
    required: bool = False
    positional: bool = False


@dataclass(frozen=True)
class Op:
    name: str
    help: str
    params: tuple[Param, ...]
    needs_actor: bool


_CARD_ID = Param("id", "Card id, like TD-17.", required=True, positional=True)
_MILESTONE = "Milestone id, like M1."
_ASSIGNEE = "Agent or person the card is assigned to."

OPS: tuple[Op, ...] = (
    Op("status", "Show the board summary and your inbox. Start here.", (), False),
    Op("list", "List cards, one line each. Done cards and epics are hidden unless you filter for them.", (
        Param("state", "Only cards in this state.", STATES),
        Param("type", "Only cards of this type.", TYPES),
        Param("assignee", _ASSIGNEE),
        Param("milestone", _MILESTONE),
        Param("parent", "Only children of this card id, like TD-3."),
        Param("label", "Only cards with this label."),
        Param("mine", "yes shows only cards assigned to you.", _YES_NO),
        Param("offset", "Number of cards to skip, like 30."),
        Param("count", "Number of cards to show, default 30."),
    ), False),
    Op("show", "Show one card with its notes.", (
        _CARD_ID, Param("all", "yes shows every note, not only the last 10.", _YES_NO)), False),
    Op("add", "Create a card. Returns the new card id.", (
        Param("title", "Short card title, one line.", required=True, positional=True),
        Param("type", "Card type, default task.", TYPES),
        Param("body", "Description of the card."),
        Param("milestone", _MILESTONE),
        Param("parent", "Parent card id, like TD-3."),
        Param("priority", "Card priority, default normal.", PRIORITIES),
        Param("assignee", _ASSIGNEE),
        Param("prefix", "Id prefix for the new card, like TD."),
        Param("links", "Comma-separated repository paths or http(s) URLs, like docs/plan.md."),
    ), True),
    Op("edit", "Change fields of a card. Moving a card to blocked needs a note saying what it waits on.", (
        _CARD_ID,
        Param("state", "New state.", STATES),
        Param("title", "New title."),
        Param("priority", "New priority.", PRIORITIES),
        Param("assignee", "Agent or person to assign the card to, or none to clear."),
        Param("milestone", "Milestone id like M1, or none to clear."),
        Param("parent", "Parent card id like TD-3, or none to clear."),
        Param("labels", "Comma-separated labels like ui,fast, or none to clear."),
        Param("links", "Comma-separated repository paths or http(s) URLs, or none to clear."),
        Param("next", "What to do next on this card, or none to clear."),
        Param("body", "New description of the card."),
        Param("note", "Note to record with this change."),
    ), True),
    Op("note", "Add a note to a card. To answer a question use kind=answer and to=<note id>.", (
        _CARD_ID,
        Param("text", "Note text; write @name to notify someone.", required=True, positional=True),
        Param("kind", "Note kind, default note.", _WRITABLE_KINDS),
        Param("to", "Note id of the question being answered, like n3."),
    ), True),
    Op("ack", "Mark inbox items as handled.", (
        Param("items", "Inbox item ids like TD-17#n3, comma-separated, or all.",
              required=True, positional=True),), True),
)

_BY_NAME = {op.name: op for op in OPS}
_NAMES = ", ".join(_BY_NAME)


def _bool(name: str, value: object) -> bool:
    text = str(value).strip().lower()
    if text in ("yes", "true"):
        return True
    if text in ("no", "false"):
        return False
    raise BadRequest(f"invalid {name} {value!r}: use yes, no")


def _int(name: str, value: object) -> int:
    try:
        return int(str(value).strip())
    except ValueError:
        raise BadRequest(f"invalid {name} {value!r}: use a whole number") from None


def _split(value: object) -> list[str]:
    parts = value if isinstance(value, (list, tuple)) else str(value).split(",")
    return [str(part).strip() for part in parts if str(part).strip()]


def _normalise(op: Op, args: Mapping[str, object]) -> dict[str, object]:
    known = {p.name for p in op.params}
    unknown = [name for name in args if name not in known]
    if unknown:
        accepted = ", ".join(p.name for p in op.params) or "none"
        raise BadRequest(f"unknown argument {unknown[0]!r} for {op.name}: use {accepted}")
    given = {k: v.strip() if isinstance(v, str) else v for k, v in args.items() if v is not None}
    given = {k: v for k, v in given.items() if str(v).strip() != "" and v != []}
    for param in op.params:
        if param.required and param.name not in given:
            raise BadRequest(f"missing argument {param.name} for {op.name}: {param.help}")
    for name in ("offset", "count"):
        if name in given:
            given[name] = _int(name, given[name])
    for name in ("mine", "all"):
        if name in given:
            given[name] = _bool(name, given[name])
    for name in ("labels", "links"):
        if name in given:
            value = given[name]
            given[name] = [] if str(value).strip().lower() == "none" else _split(value)
    if "items" in given:
        items = given["items"]
        given["items"] = "all" if str(items).strip().lower() == "all" else _split(items)
    for name, value in given.items():
        if name not in ("offset", "count", "mine", "all", "labels", "links", "items"):
            given[name] = str(value)
    return given


def _flagged(board: Board, cards) -> set[str]:
    return {card.id for card in cards if board.needs_human(card)}


def _result(result: Result, first: str) -> tuple[dict, str]:
    data = {"card": asdict(result.card), "warnings": list(result.warnings)}
    lines = [first, card_line(result.card)]
    lines.extend(f"Warning: {w}" for w in result.warnings)
    return data, "\n".join(lines)


def run_op(board: Board, name: str, args: Mapping[str, object], actor: str | None) -> tuple[dict, str]:
    op = _BY_NAME.get(str(name).strip().lower())
    if op is None:
        raise BadRequest(f"unknown operation {name!r}: use {_NAMES}")
    given = _normalise(op, args)
    actor = actor.strip() if actor is not None and actor.strip() else None
    if op.needs_actor and actor is None:
        raise BadRequest(f"{op.name} needs an identity: pass --as NAME")
    if op.name == "status":
        status = board.status(actor=actor)
        data = asdict(status)
        keys = ("you", "summary", "counts", "milestones", "no_milestone", "inbox", "problems")
        return {k: data[k] for k in keys}, render_status(status)
    if op.name == "list":
        page = board.list(**given, actor=actor)
        return asdict(page), render_list(page, _flagged(board, page.cards))
    if op.name == "show":
        card = board.show(str(given["id"]))
        flagged = _flagged(board, [card])
        text = render_card(card, bool(given.get("all")), flagged)
        return {"card": asdict(card), "warnings": []}, text
    if op.name == "add":
        title = given.pop("title")
        result = board.add(title, **given, actor=actor)
        return _result(result, f"Created {result.card.id}")
    if op.name == "edit":
        card_id = given.pop("id")
        was_unassigned = board.show(card_id).assignee is None and "assignee" not in given
        result = board.edit(card_id, **given, actor=actor)
        first = f"Updated {result.card.id}"
        if was_unassigned and result.card.assignee is not None and result.card.assignee == actor:
            first += f"\n{result.card.id} is now assigned to you ({actor})."
        return _result(result, first)
    if op.name == "note":
        card_id, text = given.pop("id"), given.pop("text")
        result = board.note(card_id, text, **given, actor=actor)
        return _result(result, f"Added {result.note.id} to {result.card.id}")
    ack = board.ack(given["items"], actor=actor)
    data = {"removed": ack.removed, "missing": ack.missing}
    lines = [f"Acknowledged {len(ack.removed)}"]
    if ack.missing:
        lines.append(f"Not in your inbox: {', '.join(ack.missing)}")
    if ack.warnings:
        data["warnings"] = list(ack.warnings)
        lines.extend(f"Warning: {w}" for w in ack.warnings)
    return data, "\n".join(lines)
