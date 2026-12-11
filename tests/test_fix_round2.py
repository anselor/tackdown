"""Review 2 fixes: MCP retries a pending registration on every tool call; control characters never
reach one-line text output."""

import io
import json

import pytest

from tackdown import board as board_module
from tackdown.board import Board
from tackdown.mcp_server import McpCore, channel_params
from tackdown.model import InboxItem
from tackdown.render import card_line, inbox_item_line, render_card, render_inbox
from tackdown.store import Store, init_board

CONTROLS = "".join(chr(c) for c in [*range(0x00, 0x20), 0x7F, *range(0x80, 0xA0)])


# -- A2.1 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tool, arguments", [
    ("tackdown_show", {"id": "PR-1"}),
    ("tackdown_list", {}),
])
def test_every_tool_call_retries_a_pending_registration(tmp_path, monkeypatch, tool, arguments):
    monkeypatch.setattr(board_module, "JOIN_TIMEOUT", 0.1)
    s = init_board(tmp_path / "proj" / "tackdown", prefix="PR")
    Board(s.root).add("x", actor="user")
    (s.root / ".lock").write_text("other")
    core = McpCore("newbie", s.root, env={}, cwd=tmp_path)
    assert core.resolved and Store(s.root).read_config().agents == []
    assert not core.call(tool, arguments)[0]
    assert Store(s.root).read_config().agents == []           # still held: still pending
    (s.root / ".lock").unlink()
    assert not core.call(tool, arguments)[0]
    assert Store(s.root).read_config().agents == ["newbie"]


def test_tool_call_retry_runs_outside_the_core_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(board_module, "JOIN_TIMEOUT", 0.1)
    s = init_board(tmp_path / "proj" / "tackdown")
    (s.root / ".lock").write_text("other")
    core = McpCore("newbie", s.root, env={}, cwd=tmp_path)
    (s.root / ".lock").unlink()
    seen = []
    real = Board._join

    def spy(self, actor):
        seen.append(core._lock.locked())
        return real(self, actor)

    monkeypatch.setattr(Board, "_join", spy)
    core.call("tackdown_list", {})
    core.call("tackdown_list", {})
    assert seen == [False]                                     # once, then nothing is pending


# -- B1 ----------------------------------------------------------------------------------------------

def _item(summary, **extra):
    fields = {"id": "PR-1#n2", "sender": "user", "time": "2026-12-11T10:00:00Z", "batch": False,
              "summary": summary}
    fields.update(extra)
    return InboxItem(**fields)


def _printable(text):
    return not any(c in CONTROLS for c in text)


def test_inbox_item_line_is_one_printable_line():
    line = inbox_item_line(_item("note: new \x1b[31mred\x1b[0m\rover\nnext\ttab\x85\x9b2J"))
    assert _printable(line)
    assert line.endswith("note: new  [31mred [0m over next tab  2J")


def test_status_inbox_batch_lines_are_cleaned():
    items = [_item("note: a\x1bb", batch=True), _item("note: c\x07d", id="PR-1#n3", batch=True)]
    for line in render_inbox(items).splitlines():
        assert _printable(line)


def test_channel_content_is_cleaned():
    content = channel_params("b", [_item("note: \x1b]0;title\x07")])["content"]
    assert _printable(content) and "\n" not in content


def test_watch_text_is_cleaned_and_json_is_unchanged(tmp_path):
    from tackdown import watch as watch_module

    s = init_board(tmp_path / "proj" / "tackdown", prefix="PR", agents=["claude"])
    board = Board(s.root)
    card = board.add("x", assignee="claude", actor="user").card
    board.note(card.id, "hi \x1b[31mred", actor="user")
    for as_json in (False, True):
        out = io.StringIO()
        reads = iter([1, 2])

        def stop(*args):
            if next(reads, None) is None:
                raise KeyboardInterrupt

        original = watch_module.time.sleep
        watch_module.time.sleep = stop
        try:
            watch_module.watch(board, "claude", show_all=True, as_json=as_json, out=out)
        finally:
            watch_module.time.sleep = original
        text = out.getvalue()
        if as_json:
            assert json.loads(text.splitlines()[0])["summary"].endswith("hi \x1b[31mred")
        else:
            assert _printable(text.rstrip("\n")) and text.count("\n") == 1


def test_titles_are_cleaned_in_rows_only():
    from tackdown.model import Card

    card = Card(id="PR-1", title="a\x1bb\x9bc", type="task", state="todo", priority="normal")
    assert _printable(card_line(card)) and "a b c" in card_line(card)
    assert "a b c" in render_card(card).splitlines()[0]


def test_mcp_inbox_line_is_cleaned():
    from tackdown.mcp_server import inbox_line

    assert _printable(inbox_line(["PR-1\x1b[2J#n2", "PR-2#n1"]))
