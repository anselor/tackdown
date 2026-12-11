import json

import pytest

from tackdown import draft
from tackdown.errors import BoardError
from tackdown.ops import run_op


def damage_inbox(board, name):
    path = board.store.root / "inbox" / f"{name}.md"
    path.write_text("<<<<<<< HEAD\n- broken\n", encoding="utf-8")
    return path


def card_text(board, card_id):
    return (board.store.root / "cards" / f"{card_id}.md").read_text(encoding="utf-8")


def test_note_to_unreadable_inbox_leaves_the_card_unchanged(board):
    c = board.add("x", actor="claude").card
    damage_inbox(board, "alpha")
    before = card_text(board, c.id)
    with pytest.raises(BoardError, match="inbox/alpha.md"):
        board.note(c.id, "@alpha look", actor="claude")
    assert card_text(board, c.id) == before


def test_answer_with_unreadable_answerer_inbox_leaves_the_card_unchanged(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "@alpha which?", kind="question", actor="claude")
    damage_inbox(board, "alpha")
    before = card_text(board, c.id)
    with pytest.raises(BoardError):
        board.note(c.id, "this", kind="answer", to="n1", actor="alpha")
    assert card_text(board, c.id) == before


def test_edit_owner_change_with_unreadable_inbox_leaves_the_card_unchanged(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    damage_inbox(board, "beta")
    before = card_text(board, c.id)
    with pytest.raises(BoardError):
        board.edit(c.id, assignee="beta", note="take it", actor="claude")
    assert card_text(board, c.id) == before
    assert board.store.read_inbox("alpha") == []


def test_submit_with_unreadable_inbox_writes_nothing_and_keeps_the_draft(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    draft.draft_add(board, c.id, "priority", "high")
    draft.draft_add(board, c.id, "note", "go")
    damage_inbox(board, "alpha")
    before = card_text(board, c.id)
    with pytest.raises(BoardError):
        draft.submit(board)
    assert card_text(board, c.id) == before
    assert len(board.store.read_draft()) == 2


def test_status_reports_unreadable_inbox_as_a_problem(board):
    damage_inbox(board, "alpha")
    status = board.status(actor="alpha")
    assert status.inbox == []
    assert any("inbox/alpha.md" in p for p in status.problems)


def test_check_reports_unreadable_inbox_once_with_the_path(board):
    damage_inbox(board, "alpha")
    problems = [p for p in board.check() if p.path == "inbox/alpha.md"]
    assert len(problems) == 1 and problems[0].level == "error"
    assert "inbox/alpha.md" not in problems[0].message


def test_list_reports_unreadable_cards(board):
    board.add("ok", actor="claude")
    (board.store.root / "cards" / "TD-7.md").write_text("no front matter\n", encoding="utf-8")
    page = board.list()
    assert [c.id for c in page.cards] == ["TD-1"]
    assert len(page.problems) == 1 and "cards/TD-7.md" in page.problems[0]
    data, text = run_op(board, "list", {}, None)
    assert data["problems"] == page.problems
    assert "Problems (1):" in text and "cards/TD-7.md" in text
    json.dumps(data)


def test_list_without_problems_has_an_empty_list(board):
    board.add("ok", actor="claude")
    data, text = run_op(board, "list", {}, None)
    assert data["problems"] == [] and "Problems" not in text


# -- draft file validation -------------------------------------------------

def write_draft(board, items):
    (board.store.root / ".draft.json").write_text(json.dumps(items), encoding="utf-8")


GOOD = {"id": "d1", "card": "TD-1", "action": "priority", "value": "high", "to": None}


@pytest.mark.parametrize("items, needle", [
    ({"id": "d1"}, "list"),
    (["text"], "item 1"),
    ([{**GOOD, "value": "mega"}], "mega"),
    ([{k: v for k, v in GOOD.items() if k != "card"}], "card"),
    ([{**GOOD, "action": "delete"}], "delete"),
    ([{**GOOD, "card": "../x"}], "card"),
    ([{**GOOD, "id": 5}], "id"),
    ([GOOD, {**GOOD, "action": "note", "value": "  "}], "item 2"),
    ([{**GOOD, "action": "answer", "value": "yes", "to": None}], "to"),
    ([{**GOOD, "action": "answer", "value": "yes", "to": "x1"}], "to"),
    ([{**GOOD, "to": "n1"}], "to"),
    ([GOOD, GOOD], "d1"),
])
def test_malformed_draft_is_refused_on_read_and_submit(board, items, needle):
    c = board.add("x", actor="claude").card
    write_draft(board, items)
    before = card_text(board, c.id)
    for call in (draft.draft_list, draft.submit, draft.draft_warnings):
        with pytest.raises(draft.DraftInvalid, match=needle) as info:
            call(board)
        assert "\n" not in str(info.value) and str(info.value).startswith(".draft.json: ")
    assert card_text(board, c.id) == before


def test_draft_with_invalid_json_is_draft_invalid(board):
    (board.store.root / ".draft.json").write_text("[{", encoding="utf-8")
    with pytest.raises(draft.DraftInvalid, match="JSON"):
        draft.draft_list(board)


def test_valid_draft_still_reads(board):
    board.add("x", actor="claude")
    write_draft(board, [GOOD, {"id": "d2", "card": "TD-1", "action": "note", "value": "hi", "to": None}])
    assert [i["id"] for i in draft.draft_list(board)] == ["d1", "d2"]
    assert draft.submit(board).applied == ["d1", "d2"]


# -- mcp -------------------------------------------------------------------

@pytest.mark.parametrize("missing", ["mcp", "anyio", "mcp_types"])
def test_mcp_without_the_extra_is_a_one_line_error(cli_dir, capsys, monkeypatch, missing):
    import sys

    from tackdown.cli import main

    for name in [m for m in sys.modules if m == missing or m.startswith(missing + ".")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, missing, None)
    assert main(["--dir", cli_dir, "--as", "alpha", "mcp"]) == 1
    err = capsys.readouterr().err
    assert err == 'error: MCP support is not installed. Install with: pip install "tackdown[mcp]"\n'


def test_mcp_actor_is_resolved_like_the_cli(cli_dir):
    from pathlib import Path

    from tackdown.board import Board
    from tackdown.errors import BadRequest
    from tackdown.mcp_server import resolve_actor

    board = Board(Path(cli_dir))
    assert resolve_actor(board, " Alpha ") == "alpha"
    with pytest.raises(BadRequest, match="invalid name"):
        resolve_actor(board, "no body")
    assert resolve_actor(board, "Newbie") == "newbie"
    assert board.store.read_config().agents == ["claude", "alpha", "newbie"]
