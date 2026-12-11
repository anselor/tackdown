"""`status` names the caller (design 20.8)."""

import json

from tackdown.board import Board
from tackdown.cli import main
from tackdown.mcp_server import McpCore
from tackdown.store import init_board


def _board(tmp_path):
    s = init_board(tmp_path / "proj" / "tackdown", agents=["alpha"])
    return s.root


def test_status_text_begins_with_the_caller(tmp_path, capsys):
    root = _board(tmp_path)
    assert main(["--dir", str(root), "--as", "alpha", "status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "You are alpha." and lines[1].startswith("Cards: ")


def test_status_text_for_the_person(tmp_path, capsys):
    root = _board(tmp_path)
    assert main(["--dir", str(root), "--as", "USER", "status"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "You are user."


def test_status_text_without_identity_is_unchanged(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    root = _board(tmp_path)
    assert main(["--dir", str(root), "status"]) == 0
    out = capsys.readouterr().out
    assert "You are" not in out and out.splitlines()[0].startswith("Cards: ")


def test_status_json_has_you(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    root = _board(tmp_path)
    assert main(["--dir", str(root), "--as", "Alpha", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["you"] == "alpha"
    assert main(["--dir", str(root), "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["you"] is None


def test_python_status_carries_you(tmp_path):
    board = Board(_board(tmp_path))
    assert board.status(actor="newbie").you == "newbie"
    assert board.status().you is None


def test_mcp_status_tool_names_the_caller_and_the_inbox_resource_does_not(tmp_path):
    root = _board(tmp_path)
    Board(root).add("x", assignee="alpha", actor="user")
    core = McpCore(None, root, env={}, cwd=tmp_path)
    core.identify("codex-mcp-client")
    is_error, text = core.call("tackdown_status", {})
    assert not is_error and text.splitlines()[0] == "You are codex."
    assert "You are" not in core.inbox_text()
