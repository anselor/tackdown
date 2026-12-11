"""Review fix round 1: the lock never spins, registration on an unwritable board, and minor fixes."""

import os
import shutil
import stat
import subprocess
import threading
import time
from pathlib import Path

import pytest

from tackdown import store as store_module
from tackdown.board import Board
from tackdown.errors import BadRequest, BoardError, NotFound
from tackdown.mcp_server import McpCore
from tackdown.mentions import find_mentions, near_misses
from tackdown.store import Store, init_board

posix_only = pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0,
                                reason="POSIX permissions, not root")


def finishes(call, seconds):
    """Run `call` in a thread; return (finished in time, result or exception)."""
    box = {}

    def run():
        try:
            box["value"] = call()
        except BaseException as error:              # noqa: BLE001 - reported to the test
            box["value"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    return not thread.is_alive(), box.get("value")


@pytest.fixture
def readonly(tmp_path):
    board = Board(init_board(tmp_path / "proj" / "tackdown", agents=["claude"]).root)
    board.add("x", actor="claude")
    root = board.store.root
    mode = root.stat().st_mode
    root.chmod(stat.S_IRUSR | stat.S_IXUSR)
    yield board
    root.chmod(mode)


# -- I1.1 the lock --------------------------------------------------------------------------------

@posix_only
def test_lock_in_an_unwritable_directory_ends_in_a_board_error(readonly):
    def take():
        with readonly.store.lock(timeout=5):
            pass

    done, value = finishes(take, 3)
    assert done and isinstance(value, BoardError)
    assert "\n" not in str(value) and "locked by another" not in str(value)


def test_lock_honours_its_deadline_whatever_the_error(tmp_path, monkeypatch):
    s = init_board(tmp_path / "tackdown")
    calls = []

    def refuse(*args, **kwargs):
        calls.append(time.monotonic())
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(store_module.os, "open", refuse)

    def take():
        with s.lock(timeout=0.3):
            pass

    done, value = finishes(take, 3)
    assert done and isinstance(value, BoardError)
    assert len(calls) < 50                                   # it slept between attempts


def test_lock_held_by_another_waits_for_the_deadline(tmp_path):
    s = init_board(tmp_path / "tackdown")
    (s.root / ".lock").write_text("other")
    began = time.monotonic()
    with pytest.raises(BoardError, match="locked by another"):
        with s.lock(timeout=0.3):
            pass
    assert time.monotonic() - began >= 0.3


# -- I1.2 registration when the board cannot be written --------------------------------------------

@posix_only
@pytest.mark.parametrize("call", [
    lambda b: b.status(actor="newbie").inbox,
    lambda b: b.list(mine=True, actor="newbie").cards,
    lambda b: b.wait_for_inbox("newbie", 0),
])
def test_reads_proceed_without_registering_on_an_unwritable_board(readonly, call):
    done, value = finishes(lambda: call(readonly), 5)
    assert done and not isinstance(value, BaseException) and not value
    assert readonly.store.read_config().agents == ["claude"]


@posix_only
def test_writes_fail_with_their_usual_error_on_an_unwritable_board(readonly):
    done, value = finishes(lambda: readonly.note("PR-1", "hi", actor="newbie"), 5)
    assert done and isinstance(value, BoardError) and "\n" not in str(value)
    done, value = finishes(lambda: readonly.note("PR-1", "hi", actor="claude"), 5)
    assert done and isinstance(value, BoardError)


def test_read_while_the_lock_is_held_proceeds_and_registers_later(tmp_path, monkeypatch):
    from tackdown import board as board_module

    monkeypatch.setattr(board_module, "JOIN_TIMEOUT", 0.2)
    board = Board(init_board(tmp_path / "proj" / "tackdown").root)
    (board.store.root / ".lock").write_text("other")
    began = time.monotonic()
    assert board.status(actor="newbie").inbox == []
    assert time.monotonic() - began < 2 and board.store.read_config().agents == []
    (board.store.root / ".lock").unlink()
    board.status(actor="newbie")
    assert board.store.read_config().agents == ["newbie"]


@posix_only
def test_mcp_start_and_identify_on_an_unwritable_board(readonly):
    done, core = finishes(lambda: McpCore("newbie", readonly.store.root, env={}, cwd=readonly.store.root), 5)
    assert done and core.resolved and core.actor == "newbie"
    assert not core.call("tackdown_status", {})[0]
    late = McpCore(None, readonly.store.root, env={}, cwd=readonly.store.root)
    done, _ = finishes(lambda: late.identify("codex-mcp-client"), 5)
    assert done and late.resolved and not late.call("tackdown_list", {})[0]
    assert readonly.store.read_config().agents == ["claude"]


def test_mcp_registration_runs_outside_the_core_lock(tmp_path, monkeypatch):
    board_dir = init_board(tmp_path / "proj" / "tackdown").root
    core = McpCore(None, board_dir, env={}, cwd=tmp_path)
    seen = []
    real = Board._join

    def spy(self, actor, *args, **kwargs):
        seen.append(core._lock.locked())
        return real(self, actor, *args, **kwargs)

    monkeypatch.setattr(Board, "_join", spy)
    core.identify("claude-code")
    assert seen and not any(seen)
    assert Store(board_dir).read_config().agents == ["claude"]


# -- M1 the join commit holds only board.md ----------------------------------------------------------

@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_join_commit_holds_only_board_md(tmp_path):
    repo = tmp_path / "repo"
    s = init_board(repo / "tackdown", agents=["claude"])
    config = s.read_config()
    config.commit = "auto"
    s.write_config(config)

    def git(*args):
        return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    git("add", "-A")
    git("commit", "-q", "-m", "initial")
    board = Board(s.root)
    board.add("x", actor="claude")                       # committed by commit: auto
    card = s.root / "cards" / "RE-1.md"
    card.write_text(card.read_text() + "hand edit\n")
    board.status(actor="third")
    assert git("log", "-1", "--format=%s").strip() == "tackdown: agent third joined"
    assert git("show", "--name-only", "--format=", "HEAD").split() == ["tackdown/board.md"]
    assert "tackdown/cards/RE-1.md" in git("status", "--porcelain")


# -- M2 a failed operation registers nothing --------------------------------------------------------

@pytest.mark.parametrize("call, error", [
    (lambda b: b.note("PR-999", "x", actor="ghost"), NotFound),
    (lambda b: b.edit("PR-999", priority="high", actor="ghost"), NotFound),
    (lambda b: b.add("x", type="nope", actor="ghost"), BadRequest),
    (lambda b: b.add("x", assignee="stranger", actor="ghost"), BadRequest),
    (lambda b: b.list(mine=True, actor="ghost", state="bogus"), BadRequest),
    (lambda b: b.note("PR-1", "x", kind="answer", actor="ghost"), BadRequest),
])
def test_failed_operations_register_nothing(tmp_path, call, error):
    board = Board(init_board(tmp_path / "proj" / "tackdown", agents=["claude"]).root)
    board.add("x", actor="claude")
    with pytest.raises(error):
        call(board)
    assert board.store.read_config().agents == ["claude"]


def test_a_new_name_may_own_the_card_it_creates(tmp_path):
    board = Board(init_board(tmp_path / "proj" / "tackdown").root)
    assert board.add("x", assignee="codex", actor="codex").card.assignee == "codex"
    assert board.store.read_config().agents == ["codex"]


# -- M3 mentions that worked before the wider pattern still work --------------------------------------

@pytest.mark.parametrize("text, found", [
    ("@claude.5 release", ["claude"]), ("@claude.2)", ["claude"]), ("@claude.0", ["claude"]),
    ("@claude-3.5 is", ["claude-3"]), ("@claude.-x", ["claude"]), ("@claude.5/a", ["claude"]),
    ("@claude.x", []), ("@gpt-5.1 ok", ["gpt-5.1"]), ("@claude.md", []),
])
def test_old_mentions_are_kept(text, found):
    assert find_mentions(text, ["user", "claude", "claude-3", "gpt-5.1"]) == found


def test_no_new_near_miss_for_a_dotted_word():
    assert near_misses("see @claude.x and @claud", ["user", "claude"]) == [("claud", "claude")]


# -- M8 init where the board's parent has no name -----------------------------------------------------

def test_default_name_falls_back_to_the_board_directory_name():
    from tackdown.store import default_board_name

    assert default_board_name(Path("/tackdown")) == "tackdown"
    assert default_board_name(Path("/srv/my-project/tackdown")) == "my-project"


def test_empty_name_is_refused(tmp_path):
    with pytest.raises(BadRequest, match="name"):
        init_board(tmp_path / "tackdown", name="  ")


# -- M4 the modern protocol decides the identity without a tool call -----------------------------------

@pytest.mark.skipif(__import__("importlib").util.find_spec("mcp") is None, reason="mcp extra not installed")
def test_modern_protocol_identifies_and_notifies_without_a_tool_call(tmp_path):
    from test_mcp_notify import _channel_messages, _session_run, _wait_for, make_board

    board_dir = make_board(tmp_path)
    core = McpCore(None, board_dir, env={}, cwd=tmp_path)

    async def scenario(session, init, sent, received):
        await _wait_for(lambda: core.resolved)
        board = Board(board_dir)
        card = board.add("x", actor="alpha").card
        board.note(card.id, "@claude look", actor="alpha")
        await _wait_for(lambda: _channel_messages(sent))
        return core.actor

    assert _session_run(core, scenario, modern=True, channel=True, client_name="claude-code") == "claude"
