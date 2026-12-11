import threading

import pytest

from tackdown.board import Board, Route
from tackdown.errors import BadRequest


def inbox(board, who):
    return [(i.id, i.sender, i.batch) for i in board.status(actor=who).inbox]


def test_mention_notifies_each_named_recipient_but_not_the_author(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "@alpha and @beta and @claude look", actor="claude")
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "claude", False)] == inbox(board, "beta")
    assert inbox(board, "claude") == []


def test_question_without_mention_goes_to_human(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "Which?", kind="question", actor="alpha")
    assert inbox(board, "user") == [(f"{c.id}#n1", "alpha", False)]


def test_human_question_without_mention_goes_to_owner_or_default(board):
    a = board.add("a", assignee="beta", actor="claude").card
    b = board.add("b", actor="claude").card
    board.note(a.id, "Why?", kind="question", actor="user")
    board.note(b.id, "Why?", kind="question", actor="user")
    assert inbox(board, "beta") == [(f"{a.id}#n1", "user", False)]
    assert inbox(board, "claude") == [(f"{b.id}#n1", "user", False)]


def test_answer_notifies_asker_and_clears_answerers_item(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "Which?", kind="question", actor="alpha")
    board.note(c.id, "Compact", kind="answer", to="n1", actor="user")
    assert inbox(board, "user") == [] and inbox(board, "alpha") == [(f"{c.id}#n2", "user", False)]


def test_owner_change_writes_change_note_and_notifies_the_new_owner_only(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    r = board.edit(c.id, assignee="beta", actor="claude")
    assert (r.card.notes[-1].kind, r.card.notes[-1].text) == ("change", "assignee alpha -> beta")
    assert inbox(board, "beta") == [(f"{c.id}#n1", "claude", False)]
    assert inbox(board, "alpha") == []
    board.edit(c.id, assignee="claude", actor="claude")
    assert inbox(board, "claude") == []


def test_edit_note_mentions_route_too(board):
    c = board.add("x", actor="claude").card
    board.edit(c.id, state="blocked", note="@user need the test server", actor="alpha")
    assert inbox(board, "user") == [(f"{c.id}#n1", "alpha", False)]


def test_ack_ids_all_and_missing(board):
    c = board.add("x", actor="claude").card
    for t in ("@alpha one", "@alpha two", "@alpha three"):
        board.note(c.id, t, actor="claude")
    r = board.ack([f"{c.id.lower()}#N1", "TD-99#n1"], actor="alpha")
    assert r.removed == [f"{c.id}#n1"] and r.missing == ["TD-99#n1"]
    assert board.ack("all", actor="alpha").removed == [f"{c.id}#n2", f"{c.id}#n3"]
    assert inbox(board, "alpha") == []


def test_wait_for_inbox(board):
    c = board.add("x", actor="claude").card
    assert board.wait_for_inbox("alpha", 0.3) is False
    threading.Timer(0.3, lambda: Board(board.store.root).note(c.id, "@alpha hi", actor="claude")).start()
    assert board.wait_for_inbox("alpha", 5) is True


def test_summary_is_kind_and_first_line_cut_to_100(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "@alpha " + "a" * 200 + "\nsecond line", actor="claude")
    board.note(c.id, "@alpha short\nsecond line", kind="question", actor="claude")
    first, second = board.store.read_inbox("alpha")
    assert first.summary == "note: @alpha " + "a" * 93 and len(first.summary) == 6 + 100
    assert second.summary == "question: @alpha short"
    board.edit(c.id, assignee="alpha", actor="user")
    assert board.store.read_inbox("alpha")[-1].summary == "change: assignee none -> alpha"


def test_one_item_per_recipient_per_note(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, assignee="alpha", note="@alpha @alpha hi", actor="claude")
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "claude", False)]


def test_notify_skips_existing_item_and_marks_batch(board):
    c = board.add("x", actor="claude").card
    note = board.note(c.id, "hello", actor="claude").note
    config = board.store.read_config()
    card = board.show(c.id)
    board._write_inboxes(board._plan_routes(config, [Route(card, note, batch=True, new_assignee="alpha")]))
    assert board._plan_routes(config, [Route(card, note, new_assignee="alpha")]) == {}
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "claude", True)]


def test_edit_with_owner_and_note_notifies_once_each(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, assignee="beta", note="@beta take it", actor="claude")
    assert [i[0] for i in inbox(board, "beta")] == [f"{c.id}#n1", f"{c.id}#n2"]
    assert inbox(board, "alpha") == []


def test_ack_warnings_and_errors(board):
    c = board.add("x", actor="claude").card
    board._after_write = lambda message: f"warned: {message}"
    board.note(c.id, "@alpha hi", actor="claude")
    r = board.ack("all", actor="alpha")
    assert r.warnings == ["warned: tackdown: ack 1 items (alpha)"]
    assert board.ack("all", actor="alpha").warnings == []
    with pytest.raises(BadRequest):
        board.ack([], actor="alpha")
    with pytest.raises(BadRequest, match="invalid name"):
        board.ack("all", actor="gh ost")
    with pytest.raises(BadRequest, match="invalid name"):
        board.wait_for_inbox("gh ost", 0)


def test_human_question_without_mention_does_not_need_the_human(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "Why?", kind="question", actor="user")
    assert board.needs_human(board.show(c.id)) is False
    assert inbox(board, "claude") == [(f"{c.id}#n1", "user", False)]


def test_question_addressed_only_to_its_author_uses_the_fallback(board):
    c = board.add("x", assignee="beta", actor="claude").card
    board.note(c.id, "@alpha which one?", kind="question", actor="alpha")
    assert inbox(board, "user") == [(f"{c.id}#n1", "alpha", False)]
    assert board.needs_human(board.show(c.id)) is True
    board.note(c.id, "@user and me?", kind="question", actor="user")
    assert inbox(board, "beta") == [(f"{c.id}#n2", "user", False)]


def test_human_question_on_a_card_the_human_owns_goes_to_default_agent(board):
    c = board.add("x", assignee="user", actor="claude").card
    board.note(c.id, "Who takes this?", kind="question", actor="user")
    assert inbox(board, "claude") == [(f"{c.id}#n1", "user", False)]
    assert board.needs_human(board.show(c.id)) is False


def test_default_agent_question_on_own_card_goes_to_the_human(board):
    c = board.add("x", assignee="claude", actor="claude").card
    board.note(c.id, "@claude ok?", kind="question", actor="claude")
    assert inbox(board, "user") == [(f"{c.id}#n1", "claude", False)]


@pytest.mark.parametrize("state", ["todo", "active"])
@pytest.mark.parametrize("author, text, owner", [
    ("user", "Why?", None), ("user", "@user why?", "user"), ("alpha", "Why?", None),
    ("alpha", "@beta why?", None), ("alpha", "@beta @user why?", None),
    ("claude", "@claude why?", "claude"), ("user", "@alpha why?", "user"),
    ("alpha", "Why?", "beta"), ("alpha", "Why?", "alpha"), ("user", "Why?", "beta"),
])
def test_needs_human_agrees_with_routing(board, state, author, text, owner):
    c = board.add("x", assignee=owner, actor="claude").card
    if state == "active":
        board.edit(c.id, state="active", actor=owner or "claude")
    board.note(c.id, text, kind="question", actor=author)
    reached = any(i[0] == f"{c.id}#n1" for i in inbox(board, "user"))
    assert board.needs_human(board.show(c.id)) is reached


# -- section 15.1: the owner is notified only while the card is active ------------------


def test_note_on_an_inactive_card_does_not_notify_the_owner(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.note(c.id, "progress report", actor="claude")
    assert inbox(board, "alpha") == []


def test_note_on_an_active_card_notifies_the_owner_but_not_the_author(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    board.note(c.id, "progress report", actor="claude")
    board.note(c.id, "my own note", actor="alpha")
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "claude", False)]


@pytest.mark.parametrize("before, after, notified", [
    ("todo", "active", True), ("active", "verify", True), ("active", "active", True),
    ("todo", "verify", False), ("blocked", "todo", False),
])
def test_edit_note_reaches_the_owner_when_active_before_or_after(board, before, after, notified):
    c = board.add("x", assignee="alpha", actor="claude").card
    if before != "todo":
        board.edit(c.id, state=before, note="setup", actor="alpha")
    seen = len(board.show(c.id).notes)
    board.edit(c.id, state=after, note="moved", actor="beta")
    written = board.show(c.id).notes[seen:]
    assert [n.kind for n in written] == (["note"] if before == after else ["change", "note"])
    expected = [(f"{c.id}#{n.id}", "beta", False) for n in written] if notified else []
    assert inbox(board, "alpha") == expected


@pytest.mark.parametrize("after", ["verify", "todo", "done"])
def test_state_change_by_another_on_an_active_card_writes_a_change_note_for_the_owner(board, after):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    card = board.edit(c.id, state=after, actor="beta").card
    assert [(n.kind, n.author, n.text) for n in card.notes] == [("change", "beta", f"state active -> {after}")]
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "beta", False)]
    assert board.store.read_inbox("alpha")[0].summary == f"change: state active -> {after}"


def test_state_change_by_another_into_active_notifies_the_owner(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="beta")
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "beta", False)]


def test_state_change_by_another_between_inactive_states_is_recorded_but_notifies_nobody(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    card = board.edit(c.id, state="verify", actor="beta").card
    assert [(n.kind, n.text) for n in card.notes] == [("change", "state todo -> verify")]
    assert inbox(board, "alpha") == []


def test_owner_changing_their_own_active_card_writes_no_note(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    board.edit(c.id, state="verify", actor="alpha")
    board.edit(c.id, priority="high", actor="beta")
    assert board.show(c.id).notes == [] and inbox(board, "alpha") == []


def test_taking_an_unowned_card_by_starting_it_writes_no_note(board):
    c = board.add("x", actor="claude").card
    card = board.edit(c.id, state="active", actor="alpha").card
    assert card.assignee == "alpha" and card.notes == []


def test_state_change_on_an_unowned_card_writes_no_change_note(board):
    c = board.add("x", actor="claude").card
    assert board.edit(c.id, state="verify", actor="beta").card.notes == []


def test_edit_without_state_change_on_an_active_card_creates_no_item(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    board.edit(c.id, title="renamed", labels=["ui"], next="ship", actor="beta")
    board.edit(c.id, state="active", actor="beta")
    assert board.show(c.id).notes == [] and inbox(board, "alpha") == []


def test_mention_in_an_edited_body_or_next_creates_no_item_and_no_warning(board):
    c = board.add("x", actor="claude").card
    r = board.edit(c.id, body="Ask @alpha and @alpah", next="@beta checks", actor="claude")
    assert r.warnings == [] and r.card.notes == []
    assert inbox(board, "alpha") == [] and inbox(board, "beta") == []
    assert board.edit(c.id, note="@alpah look", actor="claude").warnings == \
        ["@alpah is not a known name; did you mean @alpha?"]


def test_owner_change_on_an_active_card_notifies_the_new_and_the_previous_owner(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    board.edit(c.id, assignee="beta", actor="claude")
    assert inbox(board, "beta") == [(f"{c.id}#n1", "claude", False)]
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "claude", False)]


def test_owner_change_and_stop_by_another_notifies_previous_owner_of_both(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    card = board.edit(c.id, assignee="beta", state="todo", actor="claude").card
    assert [(n.kind, n.text) for n in card.notes] == [("change", "state active -> todo"),
                                                      ("change", "assignee alpha -> beta")]
    assert [i[0] for i in inbox(board, "alpha")] == [f"{c.id}#n1", f"{c.id}#n2"]
    assert [i[0] for i in inbox(board, "beta")] == [f"{c.id}#n1", f"{c.id}#n2"]


def test_taking_an_active_card_tells_the_previous_owner_only(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    board.edit(c.id, assignee="beta", state="verify", actor="beta")
    assert [n.kind for n in board.show(c.id).notes] == ["change"]
    assert inbox(board, "alpha") == [(f"{c.id}#n1", "beta", False)] and inbox(board, "beta") == []


def test_owner_change_on_an_inactive_card_does_not_notify_the_previous_owner(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, assignee="beta", state="active", actor="claude")
    assert inbox(board, "alpha") == []


# -- "needs you" follows the card's current state and owner (drift, both directions) ----


def test_needs_you_drift_question_to_human_then_card_becomes_active(board):
    c = board.add("x", assignee="beta", actor="claude").card
    board.note(c.id, "Which?", kind="question", actor="alpha")
    assert inbox(board, "user") == [(f"{c.id}#n1", "alpha", False)]
    assert board.needs_human(board.show(c.id)) is True
    board.edit(c.id, state="active", actor="beta")
    assert board.needs_human(board.show(c.id)) is False
    assert inbox(board, "user") == [(f"{c.id}#n1", "alpha", False)]


def test_needs_you_drift_question_to_owner_then_card_leaves_active(board):
    c = board.add("x", assignee="beta", actor="claude").card
    board.edit(c.id, state="active", actor="beta")
    board.note(c.id, "Which?", kind="question", actor="alpha")
    assert inbox(board, "user") == [] and board.needs_human(board.show(c.id)) is False
    board.edit(c.id, state="verify", actor="beta")
    assert board.needs_human(board.show(c.id)) is True
    assert inbox(board, "user") == []


def test_question_on_an_active_card_goes_to_its_owner_not_the_human(board):
    c = board.add("x", assignee="beta", actor="claude").card
    board.edit(c.id, state="active", actor="beta")
    board.note(c.id, "Which?", kind="question", actor="alpha")
    assert inbox(board, "beta") == [(f"{c.id}#n1", "alpha", False)]
    assert inbox(board, "user") == []
    assert board.needs_human(board.show(c.id)) is False


def test_owner_question_on_own_active_card_goes_to_the_human(board):
    c = board.add("x", assignee="beta", actor="claude").card
    board.edit(c.id, state="active", actor="beta")
    board.note(c.id, "Which?", kind="question", actor="beta")
    assert inbox(board, "user") == [(f"{c.id}#n1", "beta", False)]
    assert board.needs_human(board.show(c.id)) is True


def test_plain_note_reaching_nobody_creates_no_item(board):
    c = board.add("x", actor="claude").card
    board.note(c.id, "just recording this", actor="alpha")
    for name in ("user", "claude", "alpha", "beta"):
        assert inbox(board, name) == []
    board.note(c.id, "from the person", actor="user")          # design 20.5: the default agent
    assert inbox(board, "claude") == [(f"{c.id}#n2", "user", False)]


def test_unreadable_inbox_stops_the_note_before_any_write(board):
    c = board.add("x", assignee="alpha", actor="claude").card
    board.edit(c.id, state="active", actor="alpha")
    (board.store.root / "inbox" / "alpha.md").write_text("garbage\n")
    before = (board.store.root / "cards" / f"{c.id}.md").read_text()
    with pytest.raises(Exception, match="invalid inbox line"):
        board.note(c.id, "hello", actor="claude")
    assert (board.store.root / "cards" / f"{c.id}.md").read_text() == before
