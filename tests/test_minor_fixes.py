import json

from conftest import board_problems
from tackdown.cli import main
from tackdown.ops import run_op


def test_check_finds_duplicate_note_ids(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "one", actor="claude")
    path = board.store.root / "cards" / f"{c.id}.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "\n### n1 2026-12-06T12:00:09Z claude note\ntwo\n", encoding="utf-8")
    found = [(p.level, p.path, p.message) for p in board.check()]
    assert ("error", f"cards/{c.id}.md", "duplicate note id n1") in found


def test_check_finds_an_invalid_board_file(board):
    path = board.store.root / "board.md"
    text = path.read_text(encoding="utf-8")
    text = text.replace("default_agent: claude", "default_agent: ghost")
    text = text.replace("prefix: TD", "prefix: td")
    text = text.replace("agents: [claude, alpha, beta]", "agents: [claude, Alpha, none, claude]")
    path.write_text(text, encoding="utf-8")
    found = [p for p in board_problems(board) if p.path == "board.md"]
    messages = " | ".join(p.message for p in found)
    assert all(p.level == "error" for p in found)
    for needle in ("default_agent 'ghost'", "prefix 'td'", "'Alpha'", "'none'", "'claude' more than once"):
        assert needle in messages
    assert "board.md" not in messages


def test_check_messages_do_not_repeat_the_path(board):
    (board.store.root / "cards" / "TD-3.md").write_text("---\nid: TD-3\n", encoding="utf-8")
    problem = next(p for p in board.check() if p.path == "cards/TD-3.md")
    assert problem.message == "line 1: front matter is not closed by a '---' line"


def test_new_gitignore_covers_lock_files_drafts_and_temp_files(board):
    lines = (board.store.root / ".gitignore").read_text(encoding="utf-8").split()
    assert lines == [".lock*", ".draft.json", "*.tmp-*"]
    assert not [p for p in board.check() if p.path == ".gitignore"]


def test_check_says_how_to_update_an_old_gitignore(board):
    path = board.store.root / ".gitignore"
    path.write_text(".lock\n.draft.json\n", encoding="utf-8")
    found = [p for p in board.check() if p.path == ".gitignore"]
    assert len(found) == 1 and found[0].level == "warning"
    assert ".lock*" in found[0].message and "*.tmp-*" in found[0].message
    assert path.read_text(encoding="utf-8") == ".lock\n.draft.json\n"


def test_milestone_commit_warnings_are_returned(board):
    board._after_write = lambda message: f"warned: {message}"
    added = board.milestone_add("M5", "Release")
    assert added.warnings == ["warned: tackdown: add milestone M5"] and added.milestone.id == "M5"
    edited = board.milestone_edit("M5", state="active")
    assert edited.warnings == ["warned: tackdown: edit milestone M5"] and edited.milestone.state == "active"


def test_milestone_cli_accepts_body_and_prints_warnings(cli_dir, capsys, monkeypatch):
    from tackdown.board import Board

    assert main(["--dir", cli_dir, "milestone", "add", "M5", "Release", "--body", "First part"]) == 0
    assert main(["--dir", cli_dir, "milestone", "edit", "M5", "--body", "Second part"]) == 0
    assert Board(cli_dir).store.read_milestone("M5").body == "Second part"
    capsys.readouterr()
    monkeypatch.setattr(Board, "_after_write", lambda self, message: "not committed")
    assert main(["--dir", cli_dir, "milestone", "edit", "M5", "--state", "active"]) == 0
    assert "Warning: not committed" in capsys.readouterr().out
    assert main(["--dir", cli_dir, "milestone", "edit", "M5", "--order", "3", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["id"] == "M5" and data["order"] == 3 and data["warnings"] == ["not committed"]


def test_os_error_in_the_cli_is_one_line_and_exit_1(cli_dir, capsys, monkeypatch):
    from tackdown.board import Board

    def denied(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied", "tackdown/cards/DM-1.md")

    monkeypatch.setattr(Board, "add", denied)
    assert main(["--dir", cli_dir, "--as", "claude", "add", "x"]) == 1
    err = capsys.readouterr().err
    assert err == "error: Permission denied: tackdown/cards/DM-1.md\n"


def test_epics_without_milestone_are_grouped(board):
    board.milestone_add("M5", "Release")
    planned = board.add("Planned", "epic", milestone="M5", actor="claude").card
    loose = board.add("Loose", "epic", actor="claude").card
    board.add("Child", parent=loose.id, actor="claude")
    status = board.status()
    assert [e.id for e, _ in status.milestones[0].epics] == [planned.id]
    assert [(e.id, p.total) for e, p in status.no_milestone] == [(loose.id, 1)]
    data, text = run_op(board, "status", {}, None)
    assert [e[0]["id"] for e in data["no_milestone"]] == [loose.id]
    assert f"No milestone\n  Epic {loose.id} Loose: 0% of 1" in text


def test_no_milestone_group_is_left_out_when_empty(board):
    board.add("Card", actor="claude")
    data, text = run_op(board, "status", {}, None)
    assert data["no_milestone"] == [] and "No milestone" not in text
