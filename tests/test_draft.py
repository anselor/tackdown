import pytest

from tackdown.draft import (SubmitFailed, draft_add, draft_delete, draft_list, draft_update,
                            draft_warnings, submit)
from tackdown.errors import BadRequest


def test_queue_add_update_delete_and_board_unchanged(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    d1 = draft_add(board, c.id.lower(), "priority", "HIGH")
    d2 = draft_add(board, c.id, "note", "skip this")
    assert (d1["id"], d1["value"], d2["id"]) == ("d1", "high", "d2")
    assert draft_update(board, "d2", "skip until M6")["value"] == "skip until M6"
    draft_delete(board, "d1")
    assert [d["id"] for d in draft_list(board)] == ["d2"]
    assert board.show(c.id).priority == "normal" and board.show(c.id).notes == []


def test_draft_ids_continue_after_highest(board):
    c = board.add("x", actor="claude").card
    draft_add(board, c.id, "note", "a")
    draft_add(board, c.id, "note", "b")
    draft_delete(board, "d1")
    assert draft_add(board, c.id, "note", "c")["id"] == "d3"


def test_unknown_draft_id_lists_existing(board):
    c = board.add("x", actor="claude").card
    draft_add(board, c.id, "note", "a")
    with pytest.raises(BadRequest, match="d1"):
        draft_delete(board, "d9")
    with pytest.raises(BadRequest, match="d1"):
        draft_update(board, "d9", "x")


def test_update_revalidates_for_the_action_kind(board):
    c = board.add("x", actor="claude").card
    draft_add(board, c.id, "priority", "high")
    draft_add(board, c.id, "note", "t")
    with pytest.raises(BadRequest, match="urgent"):
        draft_update(board, "d1", "top")
    with pytest.raises(BadRequest, match="text"):
        draft_update(board, "d2", " ")
    assert draft_update(board, "d1", "LOW")["value"] == "low"


@pytest.mark.parametrize("args,needle", [(("TD-99", "note", "x"), "TD-1"),
                                         (("TD-1", "move", "x"), "priority, answer, note"),
                                         (("TD-1", "priority", "top"), "urgent"),
                                         (("TD-1", "answer", "x"), "to"),
                                         (("TD-1", "note", " "), "text")])
def test_queue_validates_on_add(board, args, needle):
    board.add("x", actor="claude")
    with pytest.raises(BadRequest, match=needle):
        draft_add(board, *args)


def test_submit_applies_everything_and_notifies_as_one_batch(board):
    a = board.add("a", assignee="alpha", actor="claude").card
    b = board.add("b", actor="claude").card
    board.edit(a.id, state="active", actor="alpha")
    board.note(a.id, "Which?", kind="question", actor="alpha")
    draft_add(board, a.id, "priority", "high")
    draft_add(board, a.id, "answer", "Compact, @beta confirm", to="n1")
    draft_add(board, b.id, "note", "Skip until M6")
    r = submit(board)
    assert r.applied == ["d1", "d2", "d3"] and draft_list(board) == []
    ca = board.show(a.id)
    assert ca.priority == "high" and [(n.kind, n.author, n.time) for n in ca.notes[1:]] == \
        [("change", "user", r.time), ("answer", "user", r.time)]
    assert ca.notes[1].text == "priority normal -> high"
    k = board.status(actor="alpha").inbox
    assert [(i.id, i.batch, i.time) for i in k] == [(f"{a.id}#n2", True, r.time),
                                                    (f"{a.id}#n3", True, r.time)]
    assert [i.id for i in board.status(actor="beta").inbox] == [f"{a.id}#n3"]
    assert [i.id for i in board.status(actor="claude").inbox] == [f"{b.id}#n1"]   # unowned: default agent
    assert board.status(actor="user").inbox == []


def test_submit_notifies_the_owner_in_any_state_unless_someone_else_is_addressed(board):
    idle = board.add("idle", assignee="alpha", actor="claude").card
    busy = board.add("busy", assignee="alpha", actor="claude").card
    board.edit(busy.id, state="active", actor="alpha")
    draft_add(board, idle.id, "priority", "high")
    draft_add(board, busy.id, "priority", "high")
    draft_add(board, idle.id, "note", "@beta see this")
    r = submit(board)
    assert [(i.id, i.batch) for i in board.status(actor="alpha").inbox] == [
        (f"{idle.id}#n1", True), (f"{busy.id}#n1", True)]
    assert [i.id for i in board.status(actor="beta").inbox] == [f"{idle.id}#n2"]
    assert board.status(actor="claude").inbox == [] and r.applied == ["d1", "d2", "d3"]


def test_submit_is_all_or_nothing(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.note(c.id, "Which?", kind="question", actor="alpha")
    draft_add(board, c.id, "priority", "high")
    draft_add(board, c.id, "answer", "Compact", to="n1")
    board.note(c.id, "Never mind, compact", kind="answer", to="n1", actor="beta")
    with pytest.raises(SubmitFailed) as e:
        submit(board)
    assert e.value.failed == [("d2", "question n1 is already answered")]
    assert board.show(c.id).priority == "normal" and len(draft_list(board)) == 2


def test_submit_reports_every_failure(board):
    a = board.add("a", actor="claude").card
    b = board.add("b", actor="claude").card
    board.note(a.id, "plain", actor="alpha")
    board.store.write_draft([
        {"id": "d1", "card": a.id, "action": "answer", "value": "x", "to": "n1"},
        {"id": "d2", "card": b.id, "action": "note", "value": "x", "to": None}])
    (board.store.root / "cards" / f"{b.id}.md").unlink()
    with pytest.raises(SubmitFailed) as e:
        submit(board)
    assert e.value.failed == [("d1", "n1 is not a question"),
                              ("d2", f"card {b.id} no longer exists")]


def test_two_answers_to_one_question_fail_the_second(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "Which?", kind="question", actor="alpha")
    draft_add(board, c.id, "answer", "a", to="n1")
    draft_add(board, c.id, "answer", "b", to="n1")
    with pytest.raises(SubmitFailed) as e:
        submit(board)
    assert e.value.failed == [("d2", "question n1 is already answered")]


def test_submit_skips_priority_already_set(board):
    c = board.add("x", actor="claude").card
    draft_add(board, c.id, "priority", "high")
    board.edit(c.id, priority="high", actor="claude")
    r = submit(board)
    assert (r.applied, r.skipped) == ([], ["d1"]) and board.show(c.id).notes == []


def test_submit_empty_queue_is_refused(board):
    with pytest.raises(BadRequest, match="nothing"):
        submit(board)


def test_submit_collects_after_write_warning(board):
    board._after_write = lambda message: "commit failed"
    c = board.add("x", actor="claude").card
    draft_add(board, c.id, "note", "hi")
    assert submit(board).warnings == ["commit failed"]


def test_draft_warnings(board):
    c = board.add("x", actor="claude").card
    draft_add(board, c.id, "note", "@alpah look")
    assert draft_warnings(board) == {"d1": ["@alpah is not a known name; did you mean @alpha?"]}
