"""Saved views of the web page: `views.json` in the board directory. No operation uses them."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from .errors import BadRequest, BoardError
from .model import TYPES

FILE = "views.json"
FILTER_KEYS = ("milestone", "type", "assignee", "label", "text", "epic", "group")
RENAMED_FILTERS = {"owner": "assignee"}          # read as the current key (design 21); never written
GROUPS = ("none", "epic", "milestone")
MAX_VIEWS = 50
MAX_NAME = 40
MAX_VALUE = 200
_KEYS = ("name", "filters")


def _unsafe(text: str) -> bool:
    """Control characters (NUL, tab, CR, LF, ...) and the Unicode line and paragraph separators."""
    return any(unicodedata.category(c) == "Cc" or c in "\u2028\u2029" for c in text)


@dataclass
class ViewsResult:
    views: list[dict]
    warnings: list[str] = field(default_factory=list)


def _filters(number: int, filters: object) -> dict[str, str]:
    if not isinstance(filters, dict):
        raise BadRequest(f"view {number}: filters must be an object with keys {', '.join(FILTER_KEYS)}")
    result = {}
    for former, current in RENAMED_FILTERS.items():
        if former in filters:
            filters = {(current if k == former and current not in filters else k): v
                       for k, v in filters.items() if k != former or current not in filters}
    for key, value in filters.items():
        if key not in FILTER_KEYS:
            raise BadRequest(f"view {number}: unknown filter {key!r}: use {', '.join(FILTER_KEYS)}")
        if not isinstance(value, str):
            raise BadRequest(f"view {number}: filter {key} must be a string")
        if _unsafe(value):
            raise BadRequest(f"view {number}: filter {key} must be one line without control characters")
        if len(value) > MAX_VALUE:
            raise BadRequest(f"view {number}: filter {key} must be at most {MAX_VALUE} characters")
        if key == "type" and value not in ("", *TYPES):
            raise BadRequest(f"view {number}: invalid type {value!r}: use {', '.join(TYPES)} or an empty string")
        if key == "group" and value not in ("", *GROUPS):
            raise BadRequest(f"view {number}: invalid group {value!r}: use {', '.join(GROUPS)} or an empty string")
        result[key] = value
    return result


def validate(data: object) -> list[dict]:
    """Check a list of views and return it normalised. Raises BadRequest with a one-line reason."""
    if not isinstance(data, list):
        raise BadRequest('views must be a JSON list of {"name": ..., "filters": {...}}')
    if len(data) > MAX_VIEWS:
        raise BadRequest(f"at most {MAX_VIEWS} views; got {len(data)}")
    result: list[dict] = []
    for number, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise BadRequest(f'view {number}: must be an object {{"name": ..., "filters": {{...}}}}')
        missing = [key for key in _KEYS if key not in item]
        if missing:
            raise BadRequest(f"view {number}: missing key {missing[0]!r}")
        unknown = [key for key in item if key not in _KEYS]
        if unknown:
            raise BadRequest(f"view {number}: unknown key {unknown[0]!r}: use {', '.join(_KEYS)}")
        if not isinstance(item["name"], str):
            raise BadRequest(f"view {number}: name must be a string")
        if _unsafe(item["name"]):
            raise BadRequest(f"view {number}: name must be one line without control characters")
        name = " ".join(item["name"].split())
        if not 1 <= len(name) <= MAX_NAME:
            raise BadRequest(f"view {number}: name must be 1 to {MAX_NAME} characters")
        used = next((i for i, view in enumerate(result, start=1) if view["name"] == name), None)
        if used is not None:
            raise BadRequest(f"view {number}: name {name!r} is used by view {used}")
        result.append({"name": name, "filters": _filters(number, item["filters"])})
    return result


def read_views(board) -> list[dict]:
    """The saved views; [] when there is no file. A damaged file raises BoardError naming views.json."""
    data = board.store.read_views()
    try:
        return validate(data)
    except BadRequest as error:
        raise BoardError(str(error), FILE) from None


def problems(board) -> list[str]:
    """Problems of views.json for `check`, one line each."""
    try:
        read_views(board)
    except BoardError as error:
        return [f"line {error.line}: {error.message}" if error.line is not None else error.message]
    return []


def save_views(board, data: object, *, timeout: float = 10.0) -> ViewsResult:
    """Replace the saved views with `data`, validated, under the board lock."""
    with board.store.lock(timeout=timeout):
        saved = validate(data)
        board.store.write_views(saved)
        result = ViewsResult(saved)
        warning = board._after_write(f"tackdown: views ({len(saved)} saved)")
        if warning:
            result.warnings.append(warning)
        return result
