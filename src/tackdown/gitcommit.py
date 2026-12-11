"""Optional auto-commit of board changes."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

# Each git command must finish well inside the board lock's stale age (store.STALE_LOCK_SECONDS).
_TIMEOUT = 10
_FILES = ("board.md", ".gitignore", "views.json")
_DIRS = ("cards", "milestones", "inbox")


def _warning(reason: str) -> str:
    reason = " ".join(reason.split()) or "unknown error"
    return f"board change was written but not committed: {reason}"


def _pathspecs(root: Path) -> list[str]:
    paths = [name for name in _FILES if (root / name).is_file()]
    for name in _DIRS:
        directory = root / name
        if directory.is_dir() and any(p.is_file() for p in directory.rglob("*")):
            paths.append(name)
    return paths


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          errors="replace", timeout=_TIMEOUT, check=False,
                          env={**os.environ, "LC_ALL": "C"})


def commit_board(root: Path, message: str, before_git: Callable[[], None] | None = None,
                 only: Sequence[str] | None = None) -> str | None:
    """Commit only the board's own files under `root`. Return None on success, else a one-line warning.

    The host repository's hooks run as for any commit. `before_git` is called before each git
    command; the board uses it to refresh its lock. `only` limits the commit to these board files.
    """
    paths = _pathspecs(root)
    if only is not None:
        paths = [p for p in paths if p in only]
    if not paths:
        return None
    refresh = before_git or (lambda: None)
    try:
        refresh()
        added = _git(root, "add", "--", *paths)
        if added.returncode != 0:
            return _warning(added.stderr or added.stdout)
        refresh()
        committed = _git(root, "commit", "-q", "-m", message, "--", *paths)
    except FileNotFoundError:
        return _warning("git is not installed")
    except subprocess.TimeoutExpired:
        return _warning(f"git did not finish within {_TIMEOUT} seconds")
    except (OSError, ValueError) as error:
        return _warning(str(error))
    if committed.returncode == 0:
        return None
    output = committed.stdout + committed.stderr
    if "nothing to commit" in output or "nothing added to commit" in output or "no changes added" in output:
        return None
    return _warning(output)
