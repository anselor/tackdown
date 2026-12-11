import json

import pytest

from tackdown.draft import draft_add, submit
from tackdown.errors import BadRequest
from tackdown.model import Milestone
from tackdown.ops import OPS, run_op


def test_ops_table_shape():
    assert [o.name for o in OPS] == ["status", "list", "show", "add", "edit", "note", "ack"]
    assert all(o.help.count(". ") <= 1 for o in OPS)
    assert {o.name for o in OPS if o.needs_actor} == {"add", "edit", "note", "ack"}
    for op in OPS:
        for p in op.params:
            assert p.help and p.help.count(". ") == 0
    choices = {p.name for op in OPS for p in op.params if p.choices}
    assert choices == {"state", "type", "priority", "kind", "mine", "all"}


def test_run_op_tolerates_small_model_habits(board):
    data, text = run_op(board, "add", {"title": "Fix it", "type": "BUG", "milestone": "", "assignee": "", "body": ""}, "alpha")
    assert data["card"]["id"] == "TD-1" and data["card"]["type"] == "bug" and text.startswith("Created TD-1")
    data, _ = run_op(board, "edit", {"id": "td-1", "state": "Active", "labels": "ui, fast", "title": ""}, "alpha")
    assert (data["card"]["state"], data["card"]["labels"], data["card"]["title"]) == ("active", ["ui", "fast"], "Fix it")
    data, _ = run_op(board, "list", {"mine": "yes", "count": "5", "offset": "0"}, "alpha")
    assert [c["id"] for c in data["cards"]] == ["TD-1"] and data["total"] == 1


@pytest.mark.parametrize("name,args,actor,needle", [
    ("frobnicate", {}, "alpha", "status, list, show, add, edit, note, ack"),
    ("add", {"title": "x"}, None, "--as"), ("show", {}, None, "id"),
    ("list", {"count": "many"}, None, "count"), ("list", {"colour": "red"}, None, "state, type, assignee"),
    ("list", {"mine": "maybe"}, "alpha", "yes, no")])
def test_run_op_errors_are_one_line_with_accepted_values(board, name, args, actor, needle):
    with pytest.raises(BadRequest) as e:
        run_op(board, name, args, actor)
    assert needle in str(e.value) and "\n" not in str(e.value)


def test_list_text_format(board, store):
    store.write_milestone(Milestone("M5", "M5", "active", 20))
    for i in range(31):
        board.add(f"Card {i}", milestone="M5", assignee="alpha", priority="high", actor="claude")
    _, text = run_op(board, "list", {}, None)
    lines = text.splitlines()
    assert lines[0] == "TD-1 type=task state=todo priority=high assignee=alpha milestone=M5 | Card 0"
    assert lines[-1] == "30 of 31 shown. Next page: offset=30"
    _, text = run_op(board, "list", {"offset": "30"}, None)
    assert text.splitlines()[-1] == "1 of 31 shown (offset 30). No more."
    _, text = run_op(board, "list", {"state": "blocked"}, None)
    assert text == "No cards match."


def test_unowned_card_row_omits_owner_and_milestone(board):
    board.add("x", actor="claude")
    _, text = run_op(board, "list", {}, None)
    assert text.splitlines()[0] == "TD-1 type=task state=todo priority=normal | x"


def test_show_names_every_field_and_prints_none(board):
    c = board.add("Fix date parsing", type="bug", actor="claude").card
    _, text = run_op(board, "show", {"id": c.id}, None)
    lines = text.splitlines()
    assert lines[0] == "TD-1 | Fix date parsing"
    assert lines[1] == "type=bug state=todo priority=normal assignee=none milestone=none"
    assert lines[2] == f"parent=none labels=none updated={board.show(c.id).updated}"


def test_show_prints_all_fields_and_several_labels(board, store):
    store.write_milestone(Milestone("M1", "M1", "active", 20))
    epic = board.add("Epic", type="epic", actor="claude").card
    c = board.add("Child", milestone="M1", parent=epic.id, assignee="alpha", actor="claude").card
    board.edit(c.id, labels=["a", "b"], actor="claude")
    _, text = run_op(board, "show", {"id": c.id}, None)
    lines = text.splitlines()
    assert lines[0] == "TD-2 | Child"
    assert lines[1] == "type=task state=todo priority=normal assignee=alpha milestone=M1"
    assert lines[2].startswith("parent=TD-1 labels=a,b updated=")


def test_list_text_when_everything_fits(board):
    board.add("a", actor="claude")
    board.add("b", actor="claude")
    _, text = run_op(board, "list", {}, None)
    assert text.splitlines()[-1] == "2 of 2 shown."


def test_status_text_shows_inbox_grouped_by_batch(board):
    a = board.add("a", assignee="alpha", actor="claude").card
    board.edit(a.id, state="active", actor="alpha")
    board.note(a.id, "Which?", kind="question", actor="alpha")
    draft_add(board, a.id, "priority", "high")
    draft_add(board, a.id, "answer", "Compact", to="n1")
    submit(board)
    board.note(a.id, "@alpha please look", actor="claude")
    data, text = run_op(board, "status", {}, "alpha")
    lines = text.splitlines()
    assert len(data["inbox"]) == 3 and set(data) == {"you", "summary", "counts", "milestones", "no_milestone", "inbox", "problems"}
    assert "Inbox (3):" in lines
    at = lines.index(next(l for l in lines if l.startswith("From user, submitted ")))
    assert lines[at].endswith(":")
    assert lines[at + 1].startswith("  ") and lines[at + 2].startswith("  ")
    assert f"{a.id}#n2" in lines[at + 1] and f"{a.id}#n3" in lines[at + 2]
    other = [l for l in lines if f"{a.id}#n4" in l]
    assert len(other) == 1 and "claude" in other[0] and not other[0].startswith("  ")
    assert lines[-1] == "Clear handled items with: ack"
    _, text = run_op(board, "status", {}, None)
    assert "Inbox" not in text


def test_show_limits_notes_unless_all(board):
    c = board.add("x", actor="claude").card
    for i in range(12):
        board.note(c.id, f"note {i}", actor="claude")
    _, text = run_op(board, "show", {"id": c.id}, None)
    assert "note 1\n" not in text and "note 11" in text and "2 earlier notes not shown (all=yes)" in text
    _, text = run_op(board, "show", {"id": c.id, "all": "yes"}, None)
    assert "note 0" in text


def test_show_marks_open_questions_with_note_ids(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "Which way?", kind="question", actor="alpha")
    _, text = run_op(board, "show", {"id": c.id}, None)
    assert "n1" in text and "OPEN QUESTION" in text
    board.note(c.id, "This way", kind="answer", to="n1", actor="user")
    _, text = run_op(board, "show", {"id": c.id}, None)
    assert "OPEN QUESTION" not in text and "n2" in text


def test_card_line_flags_question_for_human(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "Which way?", kind="question", actor="alpha")
    _, text = run_op(board, "list", {}, None)
    assert text.splitlines()[0].endswith("| x ?")


def test_warnings_are_appended_to_text(board):
    c = board.add("x", actor="claude").card
    data, text = run_op(board, "note", {"id": c.id, "text": "@alpah hi"}, "claude")
    assert text.splitlines()[-1] == "Warning: @alpah is not a known name; did you mean @alpha?"
    assert data["warnings"] and text.startswith("Added n1 to TD-1")


def test_edit_clear_values_and_ack(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    data, text = run_op(board, "edit", {"id": c.id, "assignee": "none", "labels": "none"}, "claude")
    assert data["card"]["assignee"] is None and data["card"]["labels"] == [] and text.startswith("Updated TD-1")
    board.note(c.id, "@alpha hi", actor="claude")
    data, text = run_op(board, "ack", {"items": "td-1#n2, TD-9#n1"}, "alpha")
    assert data == {"removed": ["TD-1#n2"], "missing": ["TD-9#n1"]}
    assert text.splitlines() == ["Acknowledged 1", "Not in your inbox: TD-9#n1"]
    board.note(c.id, "@alpha again", actor="claude")
    board.note(c.id, "@alpha and again", actor="claude")
    data, _ = run_op(board, "ack", {"items": "all"}, "alpha")
    assert data["removed"] == ["TD-1#n3", "TD-1#n4"]


def test_list_arguments_accept_json_arrays(board):
    c = board.add("x", actor="claude").card
    data, _ = run_op(board, "edit", {"id": c.id, "labels": ["ui", " fast "]}, "claude")
    assert data["card"]["labels"] == ["ui", "fast"]
    board.note(c.id, "@alpha hi", actor="claude")
    data, _ = run_op(board, "ack", {"items": [f"{c.id}#n1", f"{c.id.lower()}#n9"]}, "alpha")
    assert data == {"removed": [f"{c.id}#n1"], "missing": [f"{c.id.lower()}#n9"]}


def test_every_operation_returns_json_serialisable_data(board, store):
    store.write_milestone(Milestone("M5", "M5", "active", 20))
    epic = board.add("Epic", "epic", milestone="M5", actor="claude").card
    c = board.add("Work", parent=epic.id, milestone="M5", assignee="alpha", actor="claude").card
    board.note(c.id, "@alpha hi", actor="claude")
    calls = [("status", {}), ("list", {}), ("show", {"id": c.id}),
             ("add", {"title": "y"}), ("edit", {"id": c.id, "state": "active"}),
             ("note", {"id": c.id, "text": "t"}), ("ack", {"items": "all"})]
    for name, args in calls:
        data, text = run_op(board, name, args, "alpha")
        json.dumps(data)
        assert isinstance(text, str) and text
    data, _ = run_op(board, "status", {}, "alpha")
    assert data["milestones"][0]["epics"]


def test_show_keeps_open_questions_when_notes_are_truncated(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "Which way?", kind="question", actor="alpha")
    for i in range(12):
        board.note(c.id, f"filler {i}", actor="claude")
    _, text = run_op(board, "show", {"id": c.id}, None)
    assert "n1 " in text and "OPEN QUESTION" in text and "filler 0" not in text


def test_blank_values_are_dropped_and_strings_stripped(board):
    data, _ = run_op(board, "add", {"title": "  Spaced  ", "assignee": "   ", "body": "\n"}, "claude")
    assert data["card"]["title"] == "Spaced" and data["card"]["assignee"] is None


def test_blank_actor_counts_as_no_identity(board):
    with pytest.raises(BadRequest, match="--as"):
        run_op(board, "add", {"title": "x"}, "  ")
    data, text = run_op(board, "status", {}, " ")
    assert data["inbox"] is None


def test_offset_past_the_end(board):
    board.add("a", actor="claude")
    _, text = run_op(board, "list", {"offset": "5"}, None)
    assert text == "0 of 1 shown (offset 5). No more."


def test_status_without_identity_says_so(board):
    _, text = run_op(board, "status", {}, None)
    assert text.splitlines()[-1] == "No identity given, so your inbox is not shown."


def _owner_line(text):
    return any(line.startswith("You (") for line in text.splitlines())


def test_edit_says_when_caller_became_owner(board):
    c = board.add("x", actor="claude").card
    _, text = run_op(board, "edit", {"id": c.id, "state": "active"}, "alpha")
    assert text.splitlines()[:2] == ["Updated TD-1", "TD-1 is now assigned to you (alpha)."]


def test_edit_owner_line_absent_otherwise(board):
    c = board.add("x", actor="claude").card
    _, text = run_op(board, "edit", {"id": c.id, "state": "active", "assignee": "alpha"}, "alpha")
    assert not _owner_line(text)
    _, text = run_op(board, "edit", {"id": c.id, "state": "verify"}, "alpha")
    assert not _owner_line(text)
    d = board.add("y", assignee="beta", actor="claude").card
    _, text = run_op(board, "edit", {"id": d.id, "state": "active"}, "alpha")
    assert not _owner_line(text) and board.show(d.id).assignee == "beta"
    e = board.add("z", actor="claude").card
    _, text = run_op(board, "edit", {"id": e.id, "priority": "high"}, "alpha")
    assert not _owner_line(text)
