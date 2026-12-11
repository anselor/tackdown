from concurrent.futures import ThreadPoolExecutor

import pytest

from tackdown.board import Board
from tackdown.errors import BadRequest
from tackdown.model import Milestone


def test_add_allocates_ids_per_prefix_and_stamps_times(board):
    a = board.add("First", actor="alpha").card
    b = board.add("Second", type="bug", prefix="ux", actor="alpha").card
    c = board.add("Third", actor="alpha").card
    assert (a.id, b.id, c.id) == ("TD-1", "UX-1", "TD-2")
    assert a.created == a.updated == "2026-12-06T12:00:00Z" and (a.state, a.priority, a.assignee) == ("todo", "normal", None)


def test_add_validates_references(board, store):
    store.write_milestone(Milestone("M5", "M5", "active", 20))
    epic = board.add("E", type="epic", actor="claude").card
    ok = board.add("child", parent=epic.id.lower(), milestone="m5", assignee="Alpha", actor="claude").card
    assert (ok.parent, ok.milestone, ok.assignee) == (epic.id, "M5", "alpha")
    for kw, needle in [({"type": "story"}, "epic, feature, bug, task"), ({"parent": ok.id}, "epic"),
                       ({"assignee": "ghost"}, "alpha"), ({"milestone": "M9"}, "M5"), ({"priority": "top"}, "urgent"),
                       ({"prefix": "9x"}, "prefix")]:
        with pytest.raises(BadRequest, match=needle):
            board.add("x", actor="claude", **kw)
    with pytest.raises(BadRequest, match="epic"):
        board.add("x", type="epic", parent=epic.id, actor="claude")
    with pytest.raises(BadRequest, match="title"):
        board.add("  ", actor="claude")
    assert board.store.card_ids() == [epic.id, ok.id]


def test_add_writes_body_without_mention_warnings_or_items(board):
    r = board.add("x", body="ask @alpah and @alpha", actor="claude")
    assert r.card.body == "ask @alpah and @alpha" and r.warnings == []
    assert board.store.read_inbox("alpha") == []


def test_invalid_actor_is_refused_with_the_rule(board):
    with pytest.raises(BadRequest, match="invalid name 'Ghost Writer': use 1 to 40 characters"):
        board.add("x", actor="Ghost Writer")


def test_edit_state_active_claims_unowned_card(board):
    c = board.add("x", actor="claude").card
    assert board.edit(c.id, state="ACTIVE", actor="alpha").card.assignee == "alpha"
    assert board.edit(c.id, state="verify", actor="beta").card.assignee == "alpha"


def test_edit_blocked_requires_note(board):
    c = board.add("x", actor="claude").card
    with pytest.raises(BadRequest, match="note"):
        board.edit(c.id, state="blocked", actor="alpha")
    assert board.show(c.id).state == "todo"
    r = board.edit(c.id, state="blocked", note="waiting on hardware", actor="alpha")
    assert r.card.state == "blocked" and r.card.notes[-1].text == "waiting on hardware" and r.card.notes[-1].kind == "note"


def test_edit_none_clears_and_untouched_fields_stay(board):
    c = board.add("x", assignee="alpha", priority="high", actor="claude").card
    r = board.edit(c.id, assignee="none", labels=["ui", "fast"], next="do it", actor="claude").card
    assert (r.assignee, r.priority, r.labels, r.next, r.title) == (None, "high", ["ui", "fast"], "do it", "x")
    assert board.edit(c.id, labels=[], actor="claude").card.labels == []
    assert board.edit(c.id, next="NONE", actor="claude").card.next == ""


def test_edit_milestone_and_parent_validation(board, store):
    store.write_milestone(Milestone("M5", "M5", "active", 20))
    epic = board.add("E", type="epic", actor="claude").card
    c = board.add("x", actor="claude").card
    r = board.edit(c.id, milestone="m5", parent=epic.id, actor="claude").card
    assert (r.milestone, r.parent) == ("M5", epic.id)
    r = board.edit(c.id, milestone="None", parent="none", actor="claude").card
    assert (r.milestone, r.parent) == (None, None)
    with pytest.raises(BadRequest, match="epic"):
        board.edit(c.id, parent=c.id, actor="claude")
    with pytest.raises(BadRequest, match="epic"):
        board.edit(epic.id, parent=epic.id, actor="claude")
    with pytest.raises(BadRequest, match="labels"):
        board.edit(c.id, labels=["Bad Label"], actor="claude")


def test_edit_with_nothing_to_change_is_refused(board):
    c = board.add("x", actor="claude").card
    with pytest.raises(BadRequest, match="state, title, priority"):
        board.edit(c.id, actor="claude")


def test_edit_updates_timestamp_and_persists(board):
    c = board.add("x", actor="claude").card
    r = board.edit(c.id, title="y", actor="claude").card
    assert r.updated > c.updated and board.show(c.id).title == "y"


def test_edit_note_warns_about_near_miss(board):
    c = board.add("x", actor="claude").card
    r = board.edit(c.id, priority="high", note="cc @betaa", actor="claude")
    assert r.warnings == ["@betaa is not a known name; did you mean @beta?"]


def test_note_question_and_answer(board):
    c = board.add("x", actor="claude").card
    q = board.note(c.id, "Which layout?", kind="question", actor="alpha").note
    assert q.id == "n1" and [n.id for n in board.show(c.id).open_questions()] == ["n1"]
    a = board.note(c.id, "Compact", kind="answer", to="N1", actor="user").note
    assert a.ref == "n1" and board.show(c.id).open_questions() == []
    for kw, needle in [({"kind": "answer"}, "to"), ({"kind": "answer", "to": "n9"}, "n1"),
                       ({"kind": "answer", "to": "n1"}, "already answered"), ({"kind": "change"}, "note, question, answer"),
                       ({"to": "n1"}, "answer")]:
        with pytest.raises(BadRequest, match=needle):
            board.note(c.id, "t", actor="user", **kw)
    with pytest.raises(BadRequest, match="text"):
        board.note(c.id, "   ", actor="user")
    assert len(board.show(c.id).notes) == 2


def test_near_miss_mention_warns_but_succeeds(board):
    c = board.add("x", actor="claude").card
    r = board.note(c.id, "ping @alpah about @dataclass", actor="claude")
    assert r.warnings == ["@alpah is not a known name; did you mean @alpha?"]


def test_each_write_calls_after_write_once_with_message(board, monkeypatch):
    messages = []
    monkeypatch.setattr(board, "_after_write", lambda message: messages.append(message))
    c = board.add("x", actor="alpha").card
    board.edit(c.id, state="active", actor="alpha")
    board.edit(c.id, title="y", actor="alpha")
    board.note(c.id, "hi", actor="alpha")
    with pytest.raises(BadRequest):
        board.edit(c.id, actor="alpha")
    assert messages == ["tackdown: add TD-1 (alpha)", "tackdown: TD-1 todo -> active (alpha)",
                        "tackdown: edit TD-1 (alpha)", "tackdown: note on TD-1 (alpha)"]


def test_after_write_warning_is_appended_to_result(board, monkeypatch):
    monkeypatch.setattr(board, "_after_write", lambda message: "commit failed")
    assert board.add("x", actor="claude").warnings == ["commit failed"]


def test_concurrent_adds_get_distinct_ids(board):
    with ThreadPoolExecutor(8) as ex:
        ids = list(ex.map(lambda i: Board(board.store.root).add(f"c{i}", actor="claude").card.id, range(24)))
    assert len(set(ids)) == 24


def test_milestone_add_and_edit(board):
    assert board.milestone_add("M5", "Cleanup").milestone.order == 10
    assert board.milestone_add("M6", "Next").milestone.order == 20
    assert board.milestone_edit("m5", state="active").milestone.state == "active"
    with pytest.raises(BadRequest, match="planned, active, released"):
        board.milestone_edit("M5", state="open")
    with pytest.raises(BadRequest, match="exists"):
        board.milestone_add("m5", "again")
    m = board.milestone_edit("M6", title="Later", order=5, body="text").milestone
    assert (m.title, m.order, m.body) == ("Later", 5, "text") and board.store.read_milestone("M6") == m
    with pytest.raises(BadRequest, match="nothing to change"):
        board.milestone_edit("M6")


def test_add_counts_unreadable_card_files_when_allocating_ids(board, store):
    board.add("one", actor="claude")
    damaged = store.root / "cards" / "TD-5.md"
    damaged.write_text("---\nnot: [valid\n", encoding="utf-8")
    assert board.add("two", actor="claude").card.id == "TD-6"
    assert damaged.read_text(encoding="utf-8") == "---\nnot: [valid\n"


def test_edit_warns_only_for_the_note_once_per_word(board):
    c = board.add("x", actor="claude").card
    assert board.edit(c.id, body="ask @alpah", actor="claude").warnings == []
    r = board.edit(c.id, body="@alpah", next="@betaa", note="@alpah then @alpah and @betaa", actor="claude")
    assert r.warnings == ["@alpah is not a known name; did you mean @alpha?",
                          "@betaa is not a known name; did you mean @beta?"]
    assert board.edit(c.id, next="none", actor="claude").warnings == []
