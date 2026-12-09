"""Card links: validation of `links` entries, the repository root, and the files the server may serve."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote

from .frontmatter import WIDE_ITEM_CHARS
from .mentions import _strip_code
from .model import Card

MAX_FILE_BYTES = 20_000_000
IMAGE_EXTENSIONS = ("png", "jpg", "jpeg", "gif", "webp", "svg")
TEXT_EXTENSIONS = ("md", "markdown", "txt")

# Characters allowed in a link: the front matter grammar for `links` items.
_ALLOWED = re.compile(f"[{WIDE_ITEM_CHARS}]+")
_URL = re.compile(r"(?i)https?://")
_URL_HOST = re.compile(r"(?i)https?://[^/?#]+")
_MD_LINK = re.compile(r"\]\(\s*([^()\s]+)(?:\s+\"[^\"]*\")?\s*\)")
_FORBIDDEN = ((" \t\n\r", "spaces or line breaks"), (",", "commas"), ("[]", "brackets"), ("\"", "quotes"),
              ("\\", "backslashes"))


def is_url(value: str) -> bool:
    return bool(_URL.match(value))


def link_problem(value: str, *, spaces: bool = False) -> str | None:
    """Return why `value` is not a valid link, or None. Paths are relative to the repository root.

    `spaces` accepts spaces, for decoded Markdown link targets and request paths; a `links`
    entry may not contain them.
    """
    if not value:
        return "a link must not be empty"
    if not _ALLOWED.fullmatch(value.replace(" ", "_") if spaces else value):
        for chars, name in _FORBIDDEN:
            if any(c in value for c in chars):
                return f"links may not contain {name}"
        return "use ASCII letters, digits and URL punctuation only"
    if is_url(value):
        if not _URL_HOST.match(value):
            return "a URL needs a host, like https://example.org/page"
        return None
    if value.startswith("/"):
        return "absolute paths are refused: give a path relative to the repository root, like docs/plan.md"
    if value.startswith("~"):
        return "a path may not start with ~: give a path relative to the repository root"
    segments = value.split("/")
    if ":" in segments[0]:
        return "only http:// and https:// URLs are accepted; other schemes and drive letters are refused"
    for segment in segments:
        if segment == "":
            return "a path may not have an empty segment (no '//' and no trailing '/')"
        if segment == ".":
            return "a path may not have a '.' segment: write docs/plan.md, not ./docs/plan.md"
        if segment == "..":
            return "a path may not contain a '..' segment"
        if segment.lower() == ".git":
            return "a path may not point inside .git"
    return None


def kind(value: str) -> str:
    """`image`, `text` or `other`, from the file extension of a path. URLs are always `other`."""
    if is_url(value):
        return "other"
    name = value.rsplit("/", 1)[-1]
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension in IMAGE_EXTENSIONS:
        return "image"
    if extension in TEXT_EXTENSIONS:
        return "text"
    return "other"


def repo_root(board_dir: Path) -> Path:
    """The nearest directory at or above the board directory holding `.git`, else the board's parent."""
    start = Path(os.path.abspath(board_dir))
    for directory in (start, *start.parents):
        if (directory / ".git").exists():
            return directory
    return start.parent


def servable(root: Path, relative: str) -> Path | None:
    """The file for a valid relative path when the server may send it, else None.

    The resolved file (symlinks followed) must be a regular file inside the repository root, not
    inside `.git`, and at most MAX_FILE_BYTES long.
    """
    if link_problem(relative, spaces=True) is not None or is_url(relative):
        return None
    real_root = Path(os.path.realpath(root))
    target = Path(os.path.realpath(real_root / relative))
    try:
        inside = target.relative_to(real_root)
    except ValueError:
        return None
    if any(part.lower() == ".git" for part in inside.parts):
        return None
    try:
        if not target.is_file() or target.stat().st_size > MAX_FILE_BYTES:
            return None
    except OSError:
        return None
    return target


def markdown_targets(text: str) -> list[str]:
    """Relative link targets of Markdown links and images in `text`, outside code.

    Query and fragment are removed and %-escapes decoded. Targets that are not valid relative
    paths (URLs, anchors, absolute paths, `..`) are left out.
    """
    found: list[str] = []
    for match in _MD_LINK.finditer(_strip_code(text)):
        target = match.group(1)
        if is_url(target) or target.startswith(("#", "/", "<")):
            continue
        path = unquote(re.split(r"[?#]", target, maxsplit=1)[0])
        if path and not is_url(path) and link_problem(path, spaces=True) is None and path not in found:
            found.append(path)
    return found


def allowed_paths(cards: Iterable[Card]) -> set[str]:
    """Every path the server may serve: card links and relative Markdown link targets in card text."""
    allowed: set[str] = set()
    for card in cards:
        allowed.update(v for v in card.links if not is_url(v) and link_problem(v) is None)
        for text in (card.body, card.next, *(n.text for n in card.notes)):
            allowed.update(markdown_targets(text))
    return allowed
