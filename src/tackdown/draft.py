"""The person's queue of pending actions and the Submit that applies it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .board import Board, Route
from .errors import BadRequest, BoardError, NotFound
from .model import PRIORITIES, BoardConfig, Card

_ACTIONS = ("priority", "answer", "note")
_KEYS = ("id", "card", "action", "value", "to")
_DRAFT_ID = re.compile(r"d[1-9][0-9]*")
_CARD_ID = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")
_NOTE_ID = re.compile(r"n[1-9][0-9]*")
_DRAFT_FILE = ".draft.json"


class DraftInvalid(BoardError):
    """`.draft.json` cannot be read or holds an item that is not a valid queued action."""


class SubmitFailed(BadRequest):
    def __init__(self, failed: list[tuple[str, str]]):
        super().__init__("submit failed: " + "; ".join(f"{i}: {reason}" for i, reason in failed))
        self.failed = failed


@dataclass
class SubmitResult:
    applied: list[str]
    skipped: list[str]
    time: str
    warnings: list[str] = field(default_factory=list)


def _number(draft_id: str) -> int:
    return int(draft_id[1:]) if draft_id[1:].isdigit() else 0


def _normalise(board: Board, action: str, value: str) -> str:
    if action == "priority":
        return board._choice(value, "priority", PRIORITIES)
    return board._required_text(value, "text")


def _question_error(card: Card, question: str) -> str | None:
    if question not in (n.id for n in card.notes if n.kind == "question"):
        return f"{question} is not a question"
    if question not in (n.id for n in card.open_questions()):
        return f"question {question} is already answered"
    return None


def _item_problem(item: object) -> str | None:
    if not isinstance(item, dict):
        return "not a JSON object"
    missing = [key for key in _KEYS if key not in item]
    if missing:
        return f"missing key {missing[0]!r}"
    unknown = [key for key in item if key not in _KEYS]
    if unknown:
        return f"unknown key {unknown[0]!r}"
    if not isinstance(item["id"], str) or not _DRAFT_ID.fullmatch(item["id"]):
        return f"invalid id {item['id']!r}: expected d followed by a number"
    if not isinstance(item["card"], str) or not _CARD_ID.fullmatch(item["card"]):
        return f"invalid card {item['card']!r}: expected PREFIX-NUMBER"
    action, value, to = item["action"], item["value"], item["to"]
    if action not in _ACTIONS:
        return f"invalid action {action!r}: use {', '.join(_ACTIONS)}"
    if not isinstance(value, str):
        return "value must be a string"
    if action == "priority" and value not in PRIORITIES:
        return f"invalid priority {value!r}: use {', '.join(PRIORITIES)}"
    if action != "priority" and (not value.strip() or "\r" in value):
        return "value must be non-empty text without carriage returns"
    if action == "answer":
        if not isinstance(to, str) or not _NOTE_ID.fullmatch(to):
            return f"invalid to {to!r}: an answer needs the question's note id, like n3"
    elif to is not None:
        return f"invalid to {to!r}: only an answer has to"
    return None


def _read(board: Board) -> list[dict]:
    """Read `.draft.json` and check every item, so a hand-edited or damaged file is never applied."""
    try:
        items = board.store.read_draft()
    except BoardError as error:
        raise DraftInvalid(error.message, _DRAFT_FILE, error.line) from error
    seen: set[str] = set()
    for number, item in enumerate(items, start=1):
        problem = _item_problem(item)
        if problem is None and item["id"] in seen:
            problem = f"duplicate id {item['id']}"
        if problem:
            raise DraftInvalid(f"item {number}: {problem}; fix or delete the file", _DRAFT_FILE)
        seen.add(item["id"])
    return items


def _find(items: list[dict], draft_id: str) -> dict:
    for item in items:
        if item["id"] == draft_id.lower():
            return item
    ids = ", ".join(i["id"] for i in items) or "(none)"
    raise NotFound(f"no draft {draft_id!r}; drafts: {ids}")


def draft_list(board: Board) -> list[dict]:
    return _read(board)


def draft_add(board: Board, card: str, action: str, value: str, to: str | None = None) -> dict:
    with board.store.lock():
        card_id = board._card_id(card)
        action = board._choice(action, "action", _ACTIONS)
        value = _normalise(board, action, value)
        if action == "answer":
            if to is None or not to.strip():
                raise BadRequest("an answer needs to: the id of the question it answers")
            to = to.strip().lower()
            error = _question_error(board.show(card_id), to)
            if error:
                raise BadRequest(f"{error} in {card_id}")
        else:
            to = None
        items = _read(board)
        number = max((_number(i["id"]) for i in items), default=0) + 1
        item = {"id": f"d{number}", "card": card_id, "action": action, "value": value, "to": to}
        board.store.write_draft(items + [item])
        return item


def draft_update(board: Board, draft_id: str, value: str) -> dict:
    with board.store.lock():
        items = _read(board)
        item = _find(items, draft_id)
        item["value"] = _normalise(board, item["action"], value)
        board.store.write_draft(items)
        return item


def draft_delete(board: Board, draft_id: str) -> None:
    with board.store.lock():
        items = _read(board)
        item = _find(items, draft_id)
        board.store.write_draft([i for i in items if i is not item])


def draft_warnings(board: Board, config: BoardConfig | None = None) -> dict[str, list[str]]:
    if config is None:
        config = board.store.read_config()
    found = {}
    for item in _read(board):
        if item["action"] in ("answer", "note"):
            warnings = board._mention_warnings(item["value"], config)
            if warnings:
                found[item["id"]] = warnings
    return found


def submit(board: Board) -> SubmitResult:
    with board.store.lock():
        items = _read(board)
        if not items:
            raise BadRequest("nothing to submit: the queue is empty")
        config = board.store.read_config()
        human = config.human
        now = board._clock()
        cards: dict[str, Card] = {}
        routed: list[tuple[Card, object]] = []
        failed: list[tuple[str, str]] = []
        applied: list[str] = []
        skipped: list[str] = []
        for item in items:
            card_id = item["card"]
            if card_id not in cards:
                try:
                    cards[card_id] = board.store.read_card(card_id)
                except BadRequest:
                    failed.append((item["id"], f"card {card_id} no longer exists"))
                    continue
            card = cards[card_id]
            if item["action"] == "priority":
                if card.priority == item["value"]:
                    skipped.append(item["id"])
                    continue
                text = f"priority {card.priority} -> {item['value']}"
                card.priority = item["value"]
                note = board._append_note(card, "change", text, human, now)
            elif item["action"] == "answer":
                error = _question_error(card, item["to"])
                if error:
                    failed.append((item["id"], error))
                    continue
                note = board._append_note(card, "answer", item["value"], human, now, item["to"])
            else:
                note = board._append_note(card, "note", item["value"], human, now)
            card.updated = now
            routed.append((card, note))
            applied.append(item["id"])
        if failed:
            raise SubmitFailed(failed)
        updates = board._plan_routes(config, [Route(card, note, batch=True) for card, note in routed])
        for card in cards.values():
            if any(c is card for c, _ in routed):
                board.store.write_card(card)
        board._write_inboxes(updates)
        board.store.write_draft([])
        result = SubmitResult(applied, skipped, now)
        warning = board._after_write(f"tackdown: batch from {human} ({len(applied)} changes)")
        if warning:
            result.warnings.append(warning)
        return result
