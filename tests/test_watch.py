"""tackdown watch: one line per new inbox item until stopped (design 20.6)."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tackdown.board import Board
from tackdown.cli import main
from tackdown.store import init_board

SRC = str(Path(__file__).resolve().parents[1] / "src")
INTERVAL = 0.05
# The watcher sleeps between passes; the first sleep comes after the baseline read, so it creates the
# file named by TD_TEST_READY to tell the test that items written from now on count as new.
_RUN = ("import os, sys, time, types; import tackdown.watch as w; w.POLL_SECONDS = float(sys.argv[1]); "
        "ready = os.environ.get('TD_TEST_READY'); "
        "w.time = types.SimpleNamespace(**{**vars(time), 'sleep': lambda s: (ready and open(ready, 'a').close(), "
        "time.sleep(s))}); "
        "from tackdown.cli import main; sys.exit(main(sys.argv[2:]))")

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX signals")


@pytest.fixture
def board(tmp_path):
    return Board(init_board(tmp_path / "proj" / "tackdown", agents=["claude", "alpha"]).root)


def poke(board, text="@alpha look"):
    card = board.add("x", actor="claude").card
    return f"{card.id}#{board.note(card.id, text, actor='claude').note.id}"


class Watcher:
    """`tackdown watch` as a subprocess, with its standard output read line by line in a thread."""

    def __init__(self, board, *args, env_agent=None):
        env = {k: v for k, v in os.environ.items() if k not in ("TACKDOWN_AGENT", "TACKDOWN_DIR")}
        env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
        if env_agent:
            env["TACKDOWN_AGENT"] = env_agent
        self.ready = Path(board.store.root).parent / f"watch-ready-{id(self)}"
        env["TD_TEST_READY"] = str(self.ready)
        self.proc = subprocess.Popen(
            [sys.executable, "-c", _RUN, str(INTERVAL), "--dir", str(board.store.root), "watch", *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        self.lines: list[str] = []
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        for line in self.proc.stdout:
            self.lines.append(line)

    def wait_lines(self, count, seconds=10.0):
        deadline = time.monotonic() + seconds
        while len(self.lines) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        return list(self.lines)

    def settle(self, passes=6):
        """Wait until the watcher has taken its baseline (bounded), then a few more passes."""
        deadline = time.monotonic() + 10
        while not self.ready.exists() and time.monotonic() < deadline and self.proc.poll() is None:
            time.sleep(0.01)
        time.sleep(INTERVAL * passes)

    def stop(self, sig=signal.SIGTERM):
        self.proc.send_signal(sig)
        return self.finish()

    def finish(self):
        code = self.proc.wait(timeout=10)
        self._reader.join(timeout=5)
        err = self.proc.stderr.read()
        self.proc.stdout.close()
        self.proc.stderr.close()
        return code, err


def test_new_item_is_one_flushed_line_and_existing_items_are_not_printed(board):
    old = poke(board)
    w = Watcher(board, "--as", "alpha")
    w.settle()
    assert w.lines == []                                  # nothing arrives: nothing printed
    item = poke(board, "@alpha new one")
    lines = w.wait_lines(1)                               # read while the process runs: it flushed
    assert len(lines) == 1 and old not in lines[0]
    assert lines[0].startswith(f"{item} from claude, ") and lines[0].endswith(" | note: @alpha new one\n")
    code, err = w.stop()
    assert code == 0 and err == "" and w.lines == lines


def test_all_prints_existing_items_first_in_inbox_order(board):
    first, second = poke(board), poke(board)
    w = Watcher(board, "--as", "alpha", "--all")
    assert [line.split(" ", 1)[0] for line in w.wait_lines(2)] == [first, second]
    third = poke(board)
    assert w.wait_lines(3)[2].startswith(f"{third} from ")
    assert w.stop()[0] == 0


def test_each_id_is_printed_once_even_after_ack(board):
    w = Watcher(board, "--as", "alpha")
    w.settle()
    first = poke(board)
    w.wait_lines(1)
    board.ack("all", actor="alpha")
    w.settle()
    second = poke(board)
    w.wait_lines(2)
    w.settle()
    assert w.stop()[0] == 0
    assert [line.split(" ", 1)[0] for line in w.lines] == [first, second]


def test_batch_items_are_self_contained_lines(board):
    from tackdown import draft

    card = board.add("x", assignee="alpha", actor="claude").card.id
    w = Watcher(board, "--as", "alpha")
    w.settle()
    draft.draft_add(board, card, "note", "first\nsecond line")
    draft.draft_add(board, card, "priority", "high")
    result = draft.submit(board)
    lines = w.wait_lines(2)
    assert lines == [f"{card}#n1 from user, {result.time} | note: first\n",
                     f"{card}#n2 from user, {result.time} | change: priority normal -> high\n"]
    assert w.stop()[0] == 0


def test_json_lines_carry_the_status_keys(board):
    old = poke(board)
    w = Watcher(board, "--as", "alpha", "--json", "--all")
    item = None
    w.wait_lines(1)
    item = poke(board)
    lines = w.wait_lines(2)
    assert w.stop()[0] == 0
    parsed = [json.loads(line) for line in lines]
    assert [p["id"] for p in parsed] == [old, item]
    assert all(set(p) == {"id", "time", "sender", "batch", "summary"} for p in parsed)
    assert parsed[0]["sender"] == "claude" and parsed[0]["batch"] is False


def test_sigint_ends_with_exit_code_0_and_no_traceback(board):
    w = Watcher(board, "--as", "alpha")
    w.settle()
    code, err = w.stop(signal.SIGINT)
    assert code == 0 and err == "" and w.lines == []


def test_identity_from_environment_registers_the_agent(board):
    w = Watcher(board, env_agent="codex")
    w.settle()
    assert w.stop()[0] == 0
    assert board.store.read_config().agents == ["claude", "alpha", "codex"]


def test_missing_board_three_passes_exits_1_with_one_line(board):
    w = Watcher(board, "--as", "alpha")
    w.settle()
    (board.store.root / "board.md").rename(board.store.root / "board.md.away")
    code, err = w.finish()
    assert code == 1 and w.lines == [] and err.count("\n") == 1 and "board.md" in err


def test_board_missing_for_a_pass_is_retried(board):
    w = Watcher(board, "--as", "alpha")
    w.settle()
    path = board.store.root / "board.md"
    path.rename(board.store.root / "board.md.away")
    time.sleep(INTERVAL * 1.2)
    (board.store.root / "board.md.away").rename(path)
    w.settle()
    item = poke(board)
    assert w.wait_lines(1)[0].startswith(item)
    assert w.proc.poll() is None and w.stop()[0] == 0


def test_closed_stdout_ends_quietly(board):
    env = {k: v for k, v in os.environ.items() if k != "TACKDOWN_AGENT"}
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    poke(board)
    proc = subprocess.Popen([sys.executable, "-c", _RUN, str(INTERVAL), "--dir", str(board.store.root),
                             "watch", "--as", "alpha", "--all"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    proc.stdout.close()                                    # the reader is gone before the first line
    code = proc.wait(timeout=10)
    err = proc.stderr.read()
    proc.stderr.close()
    assert code == 0 and err == b""


def test_missing_identity_is_the_usual_error(board, capsys, monkeypatch):
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    assert main(["--dir", str(board.store.root), "watch"]) == 2
    err = capsys.readouterr().err
    assert err == "error: watch needs an identity: pass --as NAME\n"


def test_invalid_identity_is_refused(board, capsys):
    assert main(["--dir", str(board.store.root), "--as", "Bad Name", "watch"]) == 2
    assert "invalid name 'Bad Name'" in capsys.readouterr().err


def test_watch_is_not_an_operation_or_tool():
    from tackdown.mcp_server import tool_schemas
    from tackdown.ops import OPS

    assert "watch" not in {op.name for op in OPS}
    assert "tackdown_watch" not in {s["name"] for s in tool_schemas()}
