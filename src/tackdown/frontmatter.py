"""Front matter subset: one-line `key: value` pairs between `---` lines."""

import json
import re
from collections.abc import Collection, Sequence

from .errors import BadRequest, BoardError

_KEY = re.compile(r"([a-z][a-z_]*):(?: (.*))?")
_PLAIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_ .:/+-]*")
_ITEM = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")
# Items of the keys passed as `wide`: paths and URLs. No space, comma, bracket, quote or backslash.
WIDE_ITEM_CHARS = r"A-Za-z0-9_.~/%+:?#@!$&'()*;=-"
_WIDE_ITEM = re.compile(f"[{WIDE_ITEM_CHARS}]+")

Meta = dict[str, "str | list[str]"]


def parse(text: str, source: str = "<string>", wide: Collection[str] = ()) -> tuple[Meta, str]:
    lines = text.replace("\r\n", "\n").split("\n")

    def fail(message: str, line: int) -> BoardError:
        return BoardError(message, source, line)

    if lines[0] != "---":
        raise fail("file must start with a '---' line", 1)
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise fail("front matter is not closed by a '---' line", 1) from None

    meta: Meta = {}
    for number, line in enumerate(lines[1:end], start=2):
        match = _KEY.fullmatch(line)
        if not match:
            raise fail(f"expected 'key: value' with a lowercase key, got {line!r}", number)
        key, raw = match.group(1), (match.group(2) or "").strip()
        if key in meta:
            raise fail(f"duplicate key '{key}'", number)
        meta[key] = _parse_value(raw, number, fail, _WIDE_ITEM if key in wide else _ITEM)
    return meta, "\n".join(lines[end + 1:])


def _parse_value(raw: str, number: int, fail, item_pattern: re.Pattern) -> "str | list[str]":
    if raw.startswith('"'):
        try:
            value = json.loads(raw)
        except ValueError:
            raise fail(f"invalid quoted string {raw!r}", number) from None
        if not isinstance(value, str):
            raise fail(f"invalid quoted string {raw!r}", number)
        return value
    if raw.startswith("["):
        if not raw.endswith("]"):
            raise fail(f"list is not closed with ']': {raw!r}", number)
        inner = raw[1:-1].strip()
        if not inner:
            return []
        items = [entry.strip() for entry in inner.split(",")]
        for entry in items:
            if not item_pattern.fullmatch(entry):
                raise fail(f"invalid list item {entry!r}", number)
        return items
    return raw


def emit(meta: dict, body: str, order: Sequence[str], quoted: Collection[str] = (),
         wide: Collection[str] = (), keep_empty: Collection[str] = ()) -> str:
    """Front matter and body. Empty values are left out, except an empty list of a `keep_empty` key."""
    keys = [k for k in order if k in meta]
    keys += sorted(k for k in meta if k not in order)
    out = ["---\n"]
    for key in keys:
        value = meta[key]
        if value is None or value == "" or (value == [] and key not in keep_empty):
            continue
        if isinstance(value, list):
            for item in value:
                if key in wide:
                    if not _WIDE_ITEM.fullmatch(item):
                        raise BadRequest(f"invalid list item {item!r} for '{key}': no spaces, commas, "
                                         "brackets, quotes or backslashes")
                elif not _ITEM.fullmatch(item):
                    raise BadRequest(
                        f"invalid list item {item!r} for '{key}': use letters, digits, '_', '.', '+', '-'")
            out.append(f"{key}: [{', '.join(value)}]\n")
        else:
            out.append(f"{key}: {_scalar(key, value, quoted)}\n")
    out.append("---\n")
    out.append(body)
    return "".join(out)


def _scalar(key: str, value: str, quoted: Collection[str]) -> str:
    plain = (key not in quoted and _PLAIN.fullmatch(value) and ": " not in value
             and not value.endswith(" "))
    return value if plain else json.dumps(value, ensure_ascii=False)
