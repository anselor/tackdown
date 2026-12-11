"""`tackdown watch`: one line per new inbox item on standard output until stopped (design 20.6)."""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from dataclasses import asdict
from typing import TextIO

from .board import Board
from .errors import TackdownError
from .model import InboxItem
from .render import inbox_item_line

POLL_SECONDS = 2.0
MISSING_PASSES = 3


def _line(item: InboxItem, as_json: bool) -> str:
    if as_json:
        return json.dumps(asdict(item), ensure_ascii=False)
    return " ".join(inbox_item_line(item).split())


def _stop(signum, frame) -> None:
    raise KeyboardInterrupt


def _quiet_stdout() -> None:
    """After a broken pipe, point standard output at /dev/null so the exit flush does not fail."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (OSError, ValueError):
        pass


def watch(board: Board, actor: str, *, show_all: bool = False, as_json: bool = False,
          out: TextIO | None = None) -> int:
    """Print each inbox item of `actor` once, as it arrives. Returns the exit code."""
    out = out or sys.stdout
    signal.signal(signal.SIGTERM, _stop)
    seen: set[str] | None = None
    missing = 0
    try:
        actor = board._join(actor)
        while True:
            if not (board.store.root / "board.md").is_file():
                missing += 1
                if missing >= MISSING_PASSES:
                    print(f"error: {board.store.root / 'board.md'} not found; stopped watching",
                          file=sys.stderr, flush=True)
                    return 1
            else:
                missing = 0
                try:
                    items = board.store.read_inbox(actor)
                except (TackdownError, OSError):
                    items = None                     # transient: try again on the next pass
                if items is not None:
                    if seen is None:                 # the first read: the items already there
                        new, seen = (items if show_all else []), set()
                    else:
                        new = [i for i in items if i.id not in seen]
                    seen.update(i.id for i in items)
                    for item in new:
                        out.write(_line(item, as_json) + "\n")
                        out.flush()
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        return 0
    except BrokenPipeError:
        _quiet_stdout()
        return 0
