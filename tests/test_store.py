import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from tackdown import files
from tackdown.errors import BadRequest, BoardError
from tackdown.model import Card, InboxItem, Milestone
from tackdown.store import Store, find_board_dir, init_board


def make_card(card_id="TD-1"):
    return Card(id=card_id, title="t", type="task", state="todo")


def test_init_creates_layout(store):
    r = store.root
    assert (r / "board.md").is_file() and (r / "cards").is_dir() and (r / "milestones").is_dir() and (r / "inbox").is_dir()
    assert (r / ".gitignore").read_text() == ".lock*\n.draft.json\n*.tmp-*\n"
    assert store.read_config().names == ["user", "claude", "alpha", "beta"]


def test_init_refuses_existing_board(store):
    with pytest.raises(BadRequest):
        init_board(store.root, name="x", prefix="X", agents=["a"], default_agent="a")


def test_init_validates_names(tmp_path):
    with pytest.raises(BadRequest, match="default_agent"):
        init_board(tmp_path / "a", name="x", prefix="X", agents=["a"], default_agent="b")
    with pytest.raises(BadRequest, match="prefix"):
        init_board(tmp_path / "b", name="x", prefix="x-1", agents=["a"], default_agent="a")
    with pytest.raises(BadRequest, match="Bad Name"):
        init_board(tmp_path / "c", name="x", prefix="X", agents=["Bad Name"], default_agent="Bad Name")


def test_config_round_trip(store):
    cfg = store.read_config()
    cfg.summary = "About the board."
    store.write_config(cfg)
    assert store.read_config().summary == "About the board."


def test_card_write_read_and_missing_suggests_nearest(store):
    store.write_card(Card(id="TD-1", title="t", type="task", state="todo"))
    assert store.read_card("td-1").id == "TD-1"
    with pytest.raises(BadRequest, match="TD-1"):
        store.read_card("TD-11")


def test_card_ids_sorted_numerically(store):
    for n in (10, 2, 1):
        store.write_card(make_card(f"TD-{n}"))
    assert store.card_ids() == ["TD-1", "TD-2", "TD-10"]


def test_invalid_card_id_is_bad_request(store):
    with pytest.raises(BadRequest):
        store.read_card("../board")
    with pytest.raises(BadRequest):
        store.write_card(make_card("td-0"))


def test_read_cards_collects_bad_files_instead_of_failing(store):
    store.write_card(Card(id="TD-1", title="t", type="task", state="todo"))
    (store.root / "cards" / "TD-2.md").write_text("<<<<<<< HEAD\n---\nid: TD-2\n")
    cards, errors = store.read_cards()
    assert [c.id for c in cards] == ["TD-1"] and len(errors) == 1 and "TD-2.md" in errors[0].path


def test_filename_must_match_id(store):
    (store.root / "cards" / "TD-9.md").write_text(files.emit_card(Card(id="TD-8", title="t", type="task", state="todo")))
    _, errors = store.read_cards()
    assert len(errors) == 1


def test_milestones_sorted_by_order_then_id(store):
    store.write_milestone(Milestone(id="b", title="B", state="planned", order=1))
    store.write_milestone(Milestone(id="a", title="A", state="planned", order=1))
    store.write_milestone(Milestone(id="z", title="Z", state="active", order=0))
    assert [m.id for m in store.read_milestones()] == ["z", "a", "b"]
    assert store.milestone_ids() == ["a", "b", "z"]
    assert store.read_milestone("Z").title == "Z"
    with pytest.raises(BadRequest, match="a"):
        store.read_milestone("aa")


def test_inbox_round_trip_and_missing(store):
    assert store.read_inbox("claude") == []
    item = InboxItem(id="TD-1#n1", time="2026-12-06T10:00:00Z", sender="user", batch=False, summary="hello")
    store.write_inbox("claude", [item])
    assert store.read_inbox("claude") == [item]
    store.write_inbox("claude", [])
    assert (store.root / "inbox" / "claude.md").read_text() == ""
    assert store.read_inbox("claude") == []


def test_draft_round_trip_and_missing(store):
    assert store.read_draft() == []
    store.write_draft([{"id": "d1"}])
    assert store.read_draft() == [{"id": "d1"}]


def test_version_changes_on_any_write(store):
    v = store.version(); store.write_draft([{"id": "d1"}]); assert store.version() != v


def test_version_ignores_lock(store):
    v = store.version()
    with store.lock():
        assert store.version() == v


def test_lock_excludes_and_times_out(store):
    with store.lock():
        with pytest.raises(BoardError, match="locked"):
            with Store(store.root).lock(timeout=0.2): pass


def test_lock_released_after_exit_and_error(store):
    with pytest.raises(RuntimeError):
        with store.lock():
            raise RuntimeError("x")
    assert not (store.root / ".lock").exists()
    with store.lock(timeout=0.2): pass


def _make_stale(store, content="999999 crashed"):
    p = store.root / ".lock"; p.write_text(content)
    old = time.time() - 60; os.utime(p, (old, old))
    return p


def test_stale_lock_is_taken_over(store):
    p = _make_stale(store)
    with store.lock(timeout=0.5):
        assert p.read_text() != "999999 crashed"
    assert not p.exists()
    assert not [x for x in store.root.iterdir() if x.name.startswith(".lock")]


def test_lock_serialises_read_modify_write(store):
    counter = store.root / "counter.txt"
    counter.write_text("0")
    threads_n, loops = 4, 5

    def work():
        for _ in range(loops):
            with Store(store.root).lock():
                value = int(counter.read_text())
                time.sleep(0.005)
                counter.write_text(str(value + 1))

    threads = [threading.Thread(target=work) for _ in range(threads_n)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert int(counter.read_text()) == threads_n * loops


def test_taken_over_holder_does_not_delete_new_holders_lock(store):
    p = store.root / ".lock"
    with store.lock():
        p.write_text("other-holder")
    assert p.read_text() == "other-holder"


def test_stale_takeover_contention_never_overlaps(store):
    _make_stale(store)
    state = {"inside": 0, "max": 0}
    guard = threading.Lock()

    def work():
        with Store(store.root).lock():
            with guard:
                state["inside"] += 1
                state["max"] = max(state["max"], state["inside"])
            time.sleep(0.02)
            with guard:
                state["inside"] -= 1

    threads = [threading.Thread(target=work) for _ in range(6)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert state["max"] == 1
    assert not (store.root / ".lock").exists()


def test_late_racer_takeover_leaves_fresh_lock(store):
    p = store.root / ".lock"
    with store.lock():
        token = p.read_text()
        store._take_over_stale(p)
        assert p.read_text() == token
        with pytest.raises(BoardError, match="locked"):
            with Store(store.root).lock(timeout=0.2): pass
    assert not p.exists()


def test_old_takeover_guard_does_not_block(store):
    g = store.root / ".lock.takeover"; g.write_text("")
    old = time.time() - 60; os.utime(g, (old, old))
    _make_stale(store)
    with store.lock(timeout=1.0): pass
    assert not g.exists()


def test_fresh_takeover_guard_blocks_stale_lock_removal(store):
    g = store.root / ".lock.takeover"; g.write_text("")
    p = _make_stale(store)
    with pytest.raises(BoardError, match="locked"):
        with store.lock(timeout=0.3): pass
    assert p.read_text() == "999999 crashed" and g.exists()


def test_version_ignores_stale_lock_leftovers(store):
    v = store.version()
    (store.root / ".lock.stale-1-ab").write_text("x")
    assert store.version() == v


def test_write_is_atomic_no_temp_left(store):
    store.write_card(Card(id="TD-1", title="t", type="task", state="todo"))
    assert sorted(p.name for p in (store.root / "cards").iterdir()) == ["TD-1.md"]


def test_find_board_dir_order(tmp_path, store):
    assert find_board_dir(explicit=store.root) == store.root
    assert find_board_dir(env={"TACKDOWN_DIR": str(store.root)}, cwd=tmp_path) == store.root
    sub = tmp_path / "a" / "b"; sub.mkdir(parents=True)
    assert find_board_dir(cwd=sub, env={}) == store.root          # upward search
    with pytest.raises(BoardError, match="tackdown init"):
        find_board_dir(cwd=Path("/"), env={})


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_find_board_dir_from_git_worktree_uses_main_checkout(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    wt = tmp_path / "wt"

    def git(*args):
        subprocess.run(["git", *args], cwd=main, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    board = init_board(main / "tackdown", name="T", prefix="TD", agents=["claude"], default_agent="claude")
    git("add", "-A")
    git("commit", "-q", "-m", "init")
    git("worktree", "add", "-q", str(wt))
    assert (wt / "tackdown" / "board.md").is_file()
    assert find_board_dir(cwd=wt, env={}).resolve() == board.root.resolve()
