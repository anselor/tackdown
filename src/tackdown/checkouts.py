"""Checkouts of one project on the shared page server (design section 19).

The branch label is read from the `.git` files directly; tackdown does not run git.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterable
from pathlib import Path

from .registry import Project

_MAX_READ = 4096
_HASH = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _read_line(path: Path) -> str | None:
    """The first line of a file, reading at most 4 KB; None on any error."""
    try:
        # O_NONBLOCK: opening a FIFO must not wait for a writer. Only a regular file is read.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            raw = os.read(fd, _MAX_READ)
        finally:
            os.close(fd)
        lines = raw.decode("utf-8").splitlines()
    except (OSError, ValueError):
        return None
    return lines[0].strip() if lines else None


def _head_file(start: Path) -> Path | None:
    for directory in (start, *start.parents):
        git = directory / ".git"
        try:
            if git.is_dir():
                return git / "HEAD"
            if git.is_file():
                line = _read_line(git)
                if line is None or not line.startswith("gitdir:"):
                    return None
                target = line[len("gitdir:"):].strip()
                return directory / target / "HEAD" if target else None     # absolute `target` wins
        except OSError:
            return None
    return None


def branch_label(directory: str | Path) -> str | None:
    """The branch of the checkout that holds `directory`, the first 7 characters of the commit
    when HEAD is detached, or None when it cannot be told.

    Starts at `directory` and walks up to the first `.git`. A `.git` file with `gitdir: <path>`
    (a worktree or submodule) is followed once; `<path>` may be relative to the file's directory."""
    head = _head_file(Path(directory))
    line = _read_line(head) if head is not None else None
    if not line:
        return None
    if line.startswith("ref:"):
        ref = line[4:].strip()
        branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ""
        return branch if branch and branch.isprintable() else None
    return line[:7] if _HASH.fullmatch(line) else None


def checkout_dir(project: Project) -> str:
    """The name of the directory that holds the board directory."""
    return project.dir.parent.name or project.dir.name


def dir_labels(group: list[Project]) -> dict[str, str]:
    """The directory label of each project of a group, by project name: `checkout_dir`, or
    `<parent>/<name>` when another entry of the group has the same `checkout_dir`."""
    own = {p.name: checkout_dir(p) for p in group}
    taken = list(own.values())
    labels = {}
    for p in group:
        parent = p.dir.parent.parent.name
        labels[p.name] = f"{parent}/{own[p.name]}" if taken.count(own[p.name]) > 1 and parent else own[p.name]
    return labels


def checkouts(project: Project, served: Iterable[Project]) -> list[dict]:
    """The served checkouts of `project`'s group, plain name first then by name; `[]` for one."""
    group = sorted((p for p in served if p.group == project.group), key=lambda p: (p.name != p.group, p.name))
    if len(group) < 2:
        return []
    labels = dir_labels(group)
    return [{"name": p.name, "dir": labels[p.name], "branch": branch_label(p.dir),
             "current": p.name == project.name} for p in group]
