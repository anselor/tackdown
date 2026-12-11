import pytest

from conftest import board_problems, make_card
from tackdown.errors import BadRequest
from tackdown.model import Milestone, Note


def seed(store):
    store.write_milestone(Milestone("M5", "M5", "active", 20))
    store.write_milestone(Milestone("M4", "M4", "released", 10))
    make_card(store, "TD-1", type="epic", state="active", milestone="M5")
    make_card(store, "TD-2", state="done", milestone="M5", parent="TD-1", assignee="alpha")
    make_card(store, "TD-3", state="active", milestone="M5", parent="TD-1", assignee="alpha", priority="urgent")
    make_card(store, "TD-4", state="todo", milestone="M5", assignee="beta", priority="high", labels=["ui"])
    make_card(store, "TD-5", state="todo", milestone="M4", type="bug")


def test_status_counts_exclude_epics_and_progress_is_per_milestone(board, store):
    seed(store)
    s = board.status()
    assert s.counts == {"todo": 2, "active": 1, "blocked": 0, "verify": 0, "done": 1}
    assert [m.milestone.id for m in s.milestones] == ["M4", "M5"]
    m5 = s.milestones[1]
    assert (m5.progress.total, m5.progress.percent) == (3, 33)
    assert [(c.id, p.total, p.percent) for c, p in m5.epics] == [("TD-1", 2, 50)]
    assert s.inbox is None


def test_status_inbox_for_actor_and_bad_actor(board, store):
    seed(store)
    assert board.status(actor="alpha").inbox == []
    with pytest.raises(BadRequest, match="invalid name 'no body'"):
        board.status(actor="no body")


def test_list_defaults_exclude_done_and_epics_sorted_by_priority(board, store):
    seed(store)
    page = board.list()
    assert [c.id for c in page.cards] == ["TD-3", "TD-4", "TD-5"] and page.total == 3


def test_list_filters(board, store):
    seed(store)
    assert [c.id for c in board.list(state="done").cards] == ["TD-2"]
    assert [c.id for c in board.list(type="epic").cards] == ["TD-1"]
    assert [c.id for c in board.list(mine=True, actor="alpha").cards] == ["TD-3"]
    assert [c.id for c in board.list(parent="td-1", state="DONE").cards] == ["TD-2"]
    assert [c.id for c in board.list(label="ui").cards] == ["TD-4"]
    assert [c.id for c in board.list(milestone="m4").cards] == ["TD-5"]


@pytest.mark.parametrize("kw,needle", [({"state": "doing"}, "todo, active, blocked, verify, done"),
                                       ({"assignee": "nobody"}, "alpha"), ({"milestone": "M9"}, "M5"),
                                       ({"mine": True}, "--as"), ({"count": 0}, "count"),
                                       ({"offset": -1}, "offset"), ({"parent": "TD-99"}, "no card TD-99")])
def test_list_bad_request_names_accepted_values(board, store, kw, needle):
    seed(store)
    with pytest.raises(BadRequest, match=needle):
        board.list(**kw)


def test_list_paging_totals_at_scale(board, store):
    for i in range(1, 301):
        make_card(store, f"TD-{i}")
    p = board.list()
    assert (len(p.cards), p.total, p.offset) == (30, 300, 0)
    p = board.list(offset=290, count=50)
    assert len(p.cards) == 10
    assert len(board.list(count=1000).cards) == 300


def test_show_returns_card_and_rejects_unknown(board, store):
    seed(store)
    assert board.show("td-3").id == "TD-3"
    with pytest.raises(BadRequest, match="TD-3"):
        board.show("TD-33")


def test_broken_file_is_skipped_and_reported(board, store):
    seed(store)
    (store.root / "cards" / "TD-6.md").write_text("<<<<<<< HEAD\n")
    assert board.list().total == 3
    assert any("TD-6.md" in p for p in board.status().problems)
    assert [p.level for p in board.check() if "TD-6.md" in p.path] == ["error"]


def test_check_finds_dangling_references_and_warns_on_done_epic(board, store):
    seed(store)
    make_card(store, "TD-7", assignee="ghost")
    make_card(store, "TD-8", milestone="M9")
    make_card(store, "TD-9", parent="TD-4")
    make_card(store, "TD-10", type="epic", parent="TD-1")
    make_card(store, "TD-11", type="epic", state="done")
    make_card(store, "TD-12", parent="TD-11")
    by_card = {p.path.split("/")[-1]: p.level for p in board_problems(board)}
    assert by_card == {"TD-7.md": "error", "TD-8.md": "error", "TD-9.md": "error",
                       "TD-10.md": "error", "TD-11.md": "warning"}


def test_check_clean_board_has_no_problems(board, store):
    seed(store)
    assert board_problems(board) == []


def test_check_answer_and_inbox_references(board, store):
    from tackdown.model import InboxItem
    make_card(store, "TD-1", notes=[Note("n1", "2026-12-06T12:00:00Z", "alpha", "note", None, "x"),
                                    Note("n2", "2026-12-06T12:00:00Z", "user", "answer", "n1", "y")])
    store.write_inbox("alpha", [InboxItem("TD-1#n9", "2026-12-06T12:00:00Z", "user", False, "s"),
                                  InboxItem("TD-9#n1", "2026-12-06T12:00:00Z", "user", False, "s")])
    store.write_inbox("stranger", [])
    problems = board_problems(board)
    assert all(p.level == "error" for p in problems)
    assert sorted(p.path for p in problems) == ["cards/TD-1.md", "inbox/alpha.md", "inbox/alpha.md",
                                                 "inbox/stranger.md"]


def test_needs_human(board, store):
    make_card(store, "TD-1", notes=[Note("n1", "2026-12-06T12:00:00Z", "alpha", "question", None, "Which one?")])
    make_card(store, "TD-2", notes=[Note("n1", "2026-12-06T12:00:00Z", "alpha", "question", None, "@beta which?")])
    make_card(store, "TD-3", notes=[Note("n1", "2026-12-06T12:00:00Z", "alpha", "question", None, "@user which?"),
                                    Note("n2", "2026-12-06T12:00:01Z", "user", "answer", "n1", "this")])
    assert board.needs_human(board.show("TD-1")) and not board.needs_human(board.show("TD-2"))
    assert not board.needs_human(board.show("TD-3"))


def test_status_reports_unreadable_milestone_instead_of_raising(board, store):
    seed(store)
    (store.root / "milestones" / "M9.md").write_text("not a milestone", encoding="utf-8")
    s = board.status()
    assert [m.milestone.id for m in s.milestones] == ["M4", "M5"]
    assert len(s.problems) == 1 and "M9.md" in s.problems[0]


def test_list_mine_with_other_owner_is_refused(board, store):
    seed(store)
    with pytest.raises(BadRequest, match="mine.*assignee"):
        board.list(mine=True, assignee="beta", actor="alpha")
    assert [c.id for c in board.list(mine=True, assignee="Alpha", actor="alpha").cards] == ["TD-3"]


def test_check_reports_inbox_file_name_that_is_not_lowercase(board, store):
    (store.root / "inbox" / "Alpha.md").write_text("", encoding="utf-8")
    problems = board_problems(board)
    assert [(p.level, p.path, p.message) for p in problems] == [
        ("error", "inbox/Alpha.md", "inbox file names are lowercase")]
