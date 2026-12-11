"""Detection of @mentions in note text."""

from __future__ import annotations

import re
from collections.abc import Sequence

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1(?!`)", re.DOTALL)
_CANDIDATE = re.compile(r"(?:^|(?<=[\s(\[{]))@([A-Za-z0-9][A-Za-z0-9_-]*+(?:\.[A-Za-z0-9_-]++)*+)(?![/.][A-Za-z0-9])",
                        re.MULTILINE)
_MIN_NEAR_MISS_LENGTH = 4
_MAX_DISTANCE = 2


def _strip_code(text: str) -> str:
    kept: list[str] = []
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        match = _FENCE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
            else:
                kept.append(line)
        elif match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                and not line.strip().strip(fence[0]):
            fence = None
    return _INLINE_CODE.sub(" ", "".join(kept))


def _candidates(text: str) -> list[str]:
    return [m.group(1) for m in _CANDIDATE.finditer(_strip_code(text))]


def _levenshtein(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def find_mentions(text: str, names: Sequence[str]) -> list[str]:
    canonical = {}
    for name in names:
        canonical.setdefault(name.lower(), name)
    found: list[str] = []
    for word in _candidates(text):
        name = canonical.get(word.lower())
        if name is not None and name not in found:
            found.append(name)
    return found


def near_misses(text: str, names: Sequence[str]) -> list[tuple[str, str]]:
    lowered = [name.lower() for name in names]
    result: list[tuple[str, str]] = []
    for word in _candidates(text):
        low = word.lower()
        if low in lowered or len(word) < _MIN_NEAR_MISS_LENGTH:
            continue
        best: tuple[int, str] | None = None
        for name, name_low in zip(names, lowered):
            distance = _levenshtein(low, name_low)
            if distance <= _MAX_DISTANCE and (best is None or distance < best[0]):
                best = (distance, name)
        if best is not None:
            result.append((word, best[1]))
    return result
