import shutil
import subprocess

import pytest

from tackdown import draft
from tackdown.board import Board
from tackdown.store import init_board

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def run(repo, *args):
    return subprocess.run(args, cwd=repo, check=True, capture_output=True, text=True).stdout


def _make(tmp_path, commit):
    repo = tmp_path / "repo"
    repo.mkdir()
    store = init_board(repo / "tackdown", name="Test", prefix="TD",
                       agents=["claude", "alpha", "beta"], default_owner="claude")
    cfg = store.read_config()
    cfg.commit = commit
    store.write_config(cfg)
    run(repo, "git", "init", "-q")
    run(repo, "git", "config", "user.name", "Test")
    run(repo, "git", "config", "user.email", "test@example.com")
    run(repo, "git", "add", "-A")
    run(repo, "git", "commit", "-q", "-m", "initial board")
    return Board(store.root)


@pytest.fixture
def git_board(tmp_path):
    return _make(tmp_path, "auto")


@pytest.fixture
def git_board_off(tmp_path):
    return _make(tmp_path, "off")


def test_auto_commit_commits_only_board_paths(git_board):
    repo = git_board.store.root.parent
    (repo / "code.py").write_text("x = 1\n")
    run(repo, "git", "add", "code.py")
    (repo / "scratch.txt").write_text("wip\n")
    c = git_board.add("x", actor="alpha").card
    git_board.edit(c.id, state="active", actor="alpha")
    log = run(repo, "git", "log", "--format=%s").splitlines()
    assert log[:2] == [f"tackdown: {c.id} todo -> active (alpha)", f"tackdown: add {c.id} (alpha)"]
    assert run(repo, "git", "show", "--name-only", "--format=", "HEAD").split() == [f"tackdown/cards/{c.id}.md"]
    assert run(repo, "git", "status", "--porcelain").splitlines() == ["A  code.py", "?? scratch.txt"]


def test_commit_off_makes_no_commits(git_board_off):
    repo = git_board_off.store.root.parent
    before = run(repo, "git", "log", "--format=%H")
    git_board_off.add("x", actor="alpha")
    assert run(repo, "git", "log", "--format=%H") == before


def test_outside_a_repo_warns_and_still_writes(board, store):
    cfg = store.read_config()
    cfg.commit = "auto"
    store.write_config(cfg)
    r = board.add("x", actor="alpha")
    assert board.show(r.card.id) and any("not committed" in w for w in r.warnings)


def test_submit_makes_one_commit(git_board):
    repo = git_board.store.root.parent
    c = git_board.add("x", actor="alpha").card
    before = int(run(repo, "git", "rev-list", "--count", "HEAD"))
    draft.draft_add(git_board, c.id, "priority", "high")
    draft.draft_add(git_board, c.id, "note", "hello")
    draft.submit(git_board)
    assert int(run(repo, "git", "rev-list", "--count", "HEAD")) == before + 1
    assert run(repo, "git", "log", "-1", "--format=%s").strip() == "tackdown: batch from user (2 changes)"


def test_lock_and_draft_files_are_never_committed(git_board):
    repo = git_board.store.root.parent
    c = git_board.add("x", actor="alpha").card
    draft.draft_add(git_board, c.id, "note", "hello")
    assert (git_board.store.root / ".draft.json").exists()
    git_board.edit(c.id, state="active", actor="alpha")
    files = run(repo, "git", "log", "--name-only", "--format=").split()
    assert not any(f.endswith((".lock", ".draft.json")) for f in files)


def test_nothing_to_commit_is_success(git_board):
    from tackdown import gitcommit
    assert gitcommit.commit_board(git_board.store.root, "tackdown: noop") is None


def test_missing_git_warns(git_board, monkeypatch):
    monkeypatch.setenv("PATH", "")
    r = git_board.add("x", actor="alpha")
    assert any(w.startswith("board change was written but not committed:") for w in r.warnings)


def test_board_at_repository_root_commits_only_board_files(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    store = init_board(repo, name="Test", prefix="TD",
                       agents=["claude", "alpha", "beta"], default_owner="claude")
    cfg = store.read_config()
    cfg.commit = "auto"
    store.write_config(cfg)
    run(repo, "git", "init", "-q")
    run(repo, "git", "config", "user.name", "Test")
    run(repo, "git", "config", "user.email", "test@example.com")
    run(repo, "git", "add", "-A")
    run(repo, "git", "commit", "-q", "-m", "initial board")
    board = Board(repo)
    (repo / "code.py").write_text("x = 1\n")
    run(repo, "git", "add", "code.py")
    (repo / "scratch.txt").write_text("wip\n")
    c = board.add("x", actor="alpha").card
    assert run(repo, "git", "show", "--name-only", "--format=", "HEAD").split() == [f"cards/{c.id}.md"]
    assert run(repo, "git", "status", "--porcelain").splitlines() == ["A  code.py", "?? scratch.txt"]


def test_lock_and_draft_not_committed_without_gitignore(git_board):
    repo = git_board.store.root.parent
    (git_board.store.root / ".gitignore").unlink()
    c = git_board.add("x", actor="alpha").card
    draft.draft_add(git_board, c.id, "note", "hello")
    git_board.edit(c.id, state="active", actor="alpha")
    files = run(repo, "git", "log", "--name-only", "--format=").split()
    assert not any(f.endswith((".lock", ".draft.json")) for f in files)


@pytest.mark.parametrize("message", ["-n leading dash", "first line\nsecond line"])
def test_unusual_messages_are_committed(git_board, message):
    from tackdown import gitcommit
    repo = git_board.store.root.parent
    (git_board.store.root / "board.md").write_text(
        (git_board.store.root / "board.md").read_text() + "\n")
    assert gitcommit.commit_board(git_board.store.root, message) is None
    assert run(repo, "git", "log", "-1", "--format=%B").strip() == message


def test_git_is_capped_at_ten_seconds_and_runs_the_host_hooks(git_board, monkeypatch):
    from tackdown import gitcommit

    assert gitcommit._TIMEOUT == 10
    calls = []
    real = subprocess.run

    def spy(args, **kwargs):
        calls.append((args, kwargs.get("timeout")))
        return real(args, **kwargs)

    monkeypatch.setattr(gitcommit.subprocess, "run", spy)
    git_board.add("x", actor="alpha")
    assert calls and all(timeout == 10 for _, timeout in calls)
    assert not any("--no-verify" in args for args, _ in calls)


def test_timed_out_commit_is_a_warning(git_board, monkeypatch):
    from tackdown import gitcommit

    def slow(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(gitcommit.subprocess, "run", slow)
    r = git_board.add("x", actor="alpha")
    assert r.warnings == ["board change was written but not committed: git did not finish within 10 seconds"]
    assert git_board.show(r.card.id).title == "x"


def test_lock_is_refreshed_before_each_git_command(git_board, monkeypatch):
    import os
    import time

    from tackdown import gitcommit

    lock = git_board.store.root / ".lock"
    real_write = git_board.store.write_card

    def slow_write(card):
        real_write(card)
        old = time.time() - 25
        os.utime(lock, (old, old))

    ages = []
    real_git = gitcommit._git

    def spy(root, *args):
        ages.append(time.time() - lock.stat().st_mtime)
        result = real_git(root, *args)
        old = time.time() - 25
        os.utime(lock, (old, old))
        return result

    monkeypatch.setattr(git_board.store, "write_card", slow_write)
    monkeypatch.setattr(gitcommit, "_git", spy)
    git_board.add("x", actor="alpha")
    assert len(ages) == 2 and all(age < 5 for age in ages)
