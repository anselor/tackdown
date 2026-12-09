"""Checkouts of one project (design section 19): naming, grouping, branch label, API and listings."""

import json
import os
import threading
from pathlib import Path

import pytest

from tackdown import server as servers
from tackdown.checkouts import branch_label, checkouts
from tackdown.cli import main
from tackdown.registry import Project, Registry, checkout_name, project_url
from tackdown.server import RegistryProjects, make_server
from tackdown.store import init_board

from test_shared_server import _call
from test_settings import board_with, _set_project

SHA1 = "0123456789abcdef0123456789abcdef01234567"
SHA256 = "f" * 64


def _board(parent: Path, name: str = "Demo") -> Path:
    root = parent / "tackdown"
    init_board(root, name=name, prefix="TD", agents=["claude", "alpha"], default_owner="claude")
    return root


def _group(registry: Registry) -> list[tuple[str, str]]:
    return [(p["name"], p.get("group")) for p in registry.read()["projects"]]


# -- naming ------------------------------------------------------------------------------

def test_second_registration_gets_at_dirname_and_records_the_group(tmp_path):
    registry = Registry()
    first = _board(tmp_path / "a" / "app")
    assert registry.register(first) == Project("app", first.resolve(), "app")
    assert registry.register(board_with(tmp_path / "b" / "My Checkout", "project: app\n")).name == "app@my-checkout"
    assert _group(registry) == [("app", "app"), ("app@my-checkout", "app")]


def test_same_dirname_uses_the_parent_directory_name(tmp_path):
    registry = Registry()
    names = [registry.register(_board(tmp_path / f"r{i}" / "wt")).name for i in range(3)]
    assert names == ["wt", "wt@r1", "wt@r2"]


def test_third_registration_with_the_same_name_gets_a_number(tmp_path):
    registry = Registry()
    names = [registry.register(_board(tmp_path / f"{i}" / "p" / "wt")).name for i in range(4)]
    assert names == ["wt", "wt@p", "wt@p-2", "wt@p-3"]


def test_parent_equal_to_the_wanted_name_falls_through_to_the_wanted_name(tmp_path):
    registry = Registry()
    names = [registry.register(_board(tmp_path / f"{i}" / "wt" / "wt")).name for i in range(3)]
    assert names == ["wt", "wt@wt", "wt@wt-2"]


def test_no_usable_parent_falls_through_to_the_wanted_name():
    assert checkout_name("app", Path("/app/tackdown"), {"app"}) == "app@app"
    assert checkout_name("app", Path("/app/tackdown"), {"app", "app@app"}) == "app@app-2"
    assert checkout_name("app", Path("/...") / "app" / "tackdown", {"app"}) == "app@app"


def test_unregistering_the_first_leaves_the_others_unchanged(tmp_path):
    registry = Registry()
    dirs = [board_with(tmp_path / n, "project: app\n") for n in ("main", "feat", "fix")]
    for d in dirs:
        registry.register(d)
    assert [p.name for p in registry.projects()] == ["app", "app@feat", "app@fix"]
    assert registry.unregister(dirs[0]).name == "app"
    assert [p.name for p in registry.projects()] == ["app@feat", "app@fix"]
    for d in dirs[1:]:
        registry.register(d)
    assert [p.name for p in registry.projects()] == ["app@feat", "app@fix"]
    assert registry.register(dirs[0]).name == "app"          # a new directory takes the free plain name


def test_reregistering_keeps_the_name(tmp_path):
    registry = Registry()
    a, b = board_with(tmp_path / "one", "project: shared\n"), board_with(tmp_path / "two", "project: shared\n")
    assert [registry.register(d).name for d in (a, b)] == ["shared", "shared@two"]
    assert [registry.register(d).name for d in (b, a, b)] == ["shared@two", "shared", "shared@two"]
    assert _group(registry) == [("shared", "shared"), ("shared@two", "shared")]


def test_wanted_name_change_renames_into_the_new_group(tmp_path):
    registry = Registry()
    a, b = board_with(tmp_path / "one", "project: shared\n"), board_with(tmp_path / "two", "project: shared\n")
    registry.register(a)
    assert registry.register(b).name == "shared@two"
    _set_project(b, "other")
    assert registry.register(b) == Project("other", b.resolve(), "other")
    _set_project(b, "shared")                                  # back into the group: plain name is taken
    assert registry.register(b).name == "shared@two"
    _set_project(b, None)                                      # removed: directory-derived name
    assert registry.register(b).name == "two"
    assert _group(registry) == [("shared", "shared"), ("two", "two")]


def test_entry_without_group_has_its_name_as_group(tmp_path, state_dir):
    a, b = _board(tmp_path / "one" / "app"), _board(tmp_path / "two" / "app")
    (state_dir / "registry.json").write_text(json.dumps(
        {"server": None, "projects": [{"name": "app", "dir": str(a.resolve())}]}))
    registry = Registry()
    assert registry.projects() == [Project("app", a.resolve(), "app")]
    assert registry.register(b).name == "app@two"             # joins the group of the old entry
    assert registry.register(a).name == "app"
    assert _group(registry) == [("app", "app"), ("app@two", "app")]


def test_old_entry_with_a_numeric_suffix_is_renamed_under_its_wanted_name(tmp_path, state_dir):
    a = _board(tmp_path / "two" / "app")
    (state_dir / "registry.json").write_text(json.dumps(
        {"server": None, "projects": [{"name": "app-2", "dir": str(a.resolve())}]}))
    registry = Registry()
    assert registry.projects() == [Project("app-2", a.resolve(), "app-2")]
    assert registry.register(a).name == "app"


# -- branch label ------------------------------------------------------------------------

def _head(path: Path, text: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "HEAD").write_text(text)


def test_branch_of_a_plain_repository(tmp_path):
    _head(tmp_path / ".git", "ref: refs/heads/feature/x\n")
    assert branch_label(tmp_path) == "feature/x"


def test_board_in_a_subdirectory_walks_up(tmp_path):
    _head(tmp_path / ".git", "ref: refs/heads/main\n")
    sub = tmp_path / "a" / "b" / "tackdown"
    sub.mkdir(parents=True)
    assert branch_label(sub) == "main"


def test_worktree_file_with_an_absolute_path(tmp_path):
    _head(tmp_path / "repo" / ".git" / "worktrees" / "wt", "ref: refs/heads/topic\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {tmp_path / 'repo' / '.git' / 'worktrees' / 'wt'}\n")
    (wt / "tackdown").mkdir()
    assert branch_label(wt / "tackdown") == "topic"


def test_worktree_file_with_a_relative_path(tmp_path):
    _head(tmp_path / "meta" / "wt", "ref: refs/heads/rel\n")
    wt = tmp_path / "sub" / "wt"
    wt.mkdir(parents=True)
    (wt / ".git").write_text("gitdir: ../../meta/wt\n")
    assert branch_label(wt) == "rel"


@pytest.mark.parametrize("value,expected", [(SHA1, SHA1[:7]), (SHA256, "fffffff"), (SHA1.upper(), None),
                                            (SHA1[:39], None), (SHA1 + "0", None)])
def test_detached_head_gives_the_short_hash(tmp_path, value, expected):
    _head(tmp_path / ".git", value + "\n")
    assert branch_label(tmp_path) == expected


@pytest.mark.parametrize("text", ["", "garbage", "ref: refs/tags/v1", "ref: refs/heads/", "ref: refs/remotes/o/x"])
def test_garbage_head_gives_none(tmp_path, text):
    _head(tmp_path / ".git", text)
    assert branch_label(tmp_path) is None


def test_binary_and_missing_files_give_none(tmp_path):
    _head(tmp_path / "a" / ".git", "")
    (tmp_path / "a" / ".git" / "HEAD").write_bytes(b"\xff\xfe\x00")
    assert branch_label(tmp_path / "a") is None
    (tmp_path / "b" / ".git").mkdir(parents=True)             # no HEAD
    assert branch_label(tmp_path / "b") is None
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / ".git").write_text("not a gitdir line")
    assert branch_label(tmp_path / "c") is None
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / ".git").write_text("gitdir: ../nowhere\n")
    assert branch_label(tmp_path / "d") is None
    assert branch_label(tmp_path / "does-not-exist" / "x") is None


def test_only_one_gitdir_hop_and_four_kilobytes(tmp_path):
    (tmp_path / "meta").mkdir()
    (tmp_path / "meta" / "HEAD").write_text("gitdir: ../other\n")      # HEAD that is itself a pointer
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "HEAD").write_text("ref: refs/heads/deep\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: ../meta\n")
    assert branch_label(wt) is None
    _head(tmp_path / "big" / ".git", "ref: refs/heads/" + "x" * 5000 + "\n")
    assert branch_label(tmp_path / "big") == "x" * (4096 - len("ref: refs/heads/"))


# -- checkouts list ----------------------------------------------------------------------

def test_checkouts_content_and_order(tmp_path):
    _head(tmp_path / "w" / ".git", "ref: refs/heads/b-main\n")
    plain = Project("app", _board(tmp_path / "w"), "app")
    zed = Project("app@zed", _board(tmp_path / "z"), "app")
    alpha = Project("app@alpha", _board(tmp_path / "a"), "app")
    other = Project("other", tmp_path / "o", "other")
    result = checkouts(zed, [zed, other, alpha, plain])
    assert [c["name"] for c in result] == ["app", "app@alpha", "app@zed"]
    assert result[0] == {"name": "app", "dir": "w", "branch": "b-main", "current": False}
    assert result[2] == {"name": "app@zed", "dir": "z", "branch": None, "current": True}
    assert checkouts(other, [zed, other, alpha, plain]) == []


# -- server ------------------------------------------------------------------------------

@pytest.fixture
def shared():
    registry = Registry()
    server = make_server(RegistryProjects(registry), port=0)
    server.token = "t"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    yield registry, port
    server.shutdown()
    server.server_close()


def test_api_board_lists_checkouts_and_routes_accept_at(shared, tmp_path):
    registry, port = shared
    a, b, c = (board_with(tmp_path / n, "project: app\n") for n in ("one", "two", "three"))
    other = _board(tmp_path / "solo")
    _head(tmp_path / "two" / ".git", "ref: refs/heads/side\n")
    for d in (a, b, c, other):
        registry.register(d)
    s, d, _ = _call(port, "GET", "/p/app@two/api/board")
    assert s == 200 and d["project"]["name"] == "app@two" and d["project"]["served"] == 4
    assert d["project"]["checkouts"] == [
        {"name": "app", "dir": "one", "branch": None, "current": False},
        {"name": "app@three", "dir": "three", "branch": None, "current": False},
        {"name": "app@two", "dir": "two", "branch": "side", "current": True}]
    assert _call(port, "GET", "/p/app%40two/api/board")[1]["project"]["name"] == "app@two"
    assert _call(port, "GET", "/p/solo/api/board")[1]["project"]["checkouts"] == []
    s, _, response = _call(port, "GET", "/p/app@two")
    assert s == 301 and response.getheader("Location") == "/p/app@two/"
    s, raw, _ = _call(port, "GET", "/p/app@two/")
    assert s == 200 and b"checkoutSel" in raw
    assert _call(port, "GET", "/api/server")[1]["projects"] == ["app", "app@two", "app@three", "solo"]


def test_unknown_at_name_is_404(shared, tmp_path):
    _, port = shared
    assert _call(port, "GET", "/p/app@nope/api/board")[0] == 404


def test_solo_has_no_checkouts(tmp_path):
    board = board_with(tmp_path / "one", "project: app\n")
    server = make_server(board, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        assert _call(port, "GET", "/p/app/api/board")[1]["project"] == {"name": "app", "served": 1, "checkouts": []}
    finally:
        server.shutdown()
        server.server_close()


def test_root_list_groups_checkouts_under_one_heading(shared, tmp_path):
    registry, port = shared
    a, b = (board_with(tmp_path / n, "project: app\n") for n in ("one", "two"))
    _head(tmp_path / "two" / ".git", "ref: refs/heads/side\n")
    registry.register(a)
    registry.register(b)
    registry.register(_board(tmp_path / "solo"))
    page = _call(port, "GET", "/")[1].decode()
    assert page.count('<th colspan="4">app</th>') == 1
    assert '<a href="/p/app/">one</a>' in page
    assert '<a href="/p/app@two/">two (side)</a>' in page
    assert '<a href="/p/solo/">solo</a>' in page
    assert page.index(">app</th>") < page.index(">one<") < page.index(">two (side)<") < page.index(">solo<")


def test_status_shows_the_branch_when_known(tmp_path, capsys):
    a, b = board_with(tmp_path / "one", "project: app\n"), board_with(tmp_path / "two", "project: app\n")
    _head(tmp_path / "two" / ".git", "ref: refs/heads/side\n")
    registry = Registry()
    registry.register(a)
    registry.register(b)
    assert main(["serve", "--status"]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith("  app")]
    assert len(lines) == 2 and not lines[0].endswith("branch side") and lines[1].endswith("  branch side")
    assert main(["--json", "serve", "--status"]) == 0
    rows = json.loads(capsys.readouterr().out)["projects"]
    assert [(r["name"], r["branch"]) for r in rows] == [("app", None), ("app@two", "side")]


def test_unregister_by_directory_works_for_an_at_name(tmp_path, capsys):
    a, b = board_with(tmp_path / "one", "project: app\n"), board_with(tmp_path / "two", "project: app\n")
    registry = Registry()
    registry.register(a)
    registry.register(b)
    assert main(["--dir", str(b), "serve", "--unregister"]) == 0
    assert "Removed app@two from the registry." in capsys.readouterr().out
    assert [p.name for p in registry.projects()] == ["app"]


def test_page_has_a_labelled_checkout_select():
    html = (Path(servers.__file__).parent / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="checkoutSel" class="hidden" aria-label="Checkout"' in html
    assert 'encodeURIComponent(e.target.value).replace(/%40/g, "@")' in html


# -- one URL form for `@` ----------------------------------------------------------------

def test_file_links_use_the_literal_at_and_both_forms_are_served(shared, tmp_path):
    import tackdown

    registry, port = shared
    a, b = board_with(tmp_path / "one", "project: app\n"), board_with(tmp_path / "two", "project: app\n")
    (tmp_path / "two" / "notes.md").write_text("hello\n")
    tackdown.Board(b).add("Linked", links=["notes.md"], actor="claude")
    registry.register(a)
    registry.register(b)
    for form in ("app@two", "app%40two"):
        s, d, _ = _call(port, "GET", f"/p/{form}/api/card/DM-1")
        assert s == 200 and d["links"][0]["href"] == "/p/app@two/files/notes.md"
        assert _call(port, "GET", f"/p/{form}/files/notes.md")[1] == b"hello\n"
        assert _call(port, "GET", f"/p/{form}/api/version")[0] == 200
    assert _call(port, "GET", "/p/app%40two")[2].getheader("Location") == "/p/app@two/"
    entry = {"host": "127.0.0.1", "port": 1}
    assert project_url(entry, "app@two") == "http://127.0.0.1:1/p/app@two/"


def test_page_normalises_a_typed_percent_40():
    html = (Path(servers.__file__).parent / "web" / "index.html").read_text(encoding="utf-8")
    assert '[0].replace(/%40/gi, "@");' in html


# -- non-regular files -------------------------------------------------------------------

def _label_within(path, seconds=3):
    out = []
    thread = threading.Thread(target=lambda: out.append(branch_label(path)), daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "branch_label blocked"
    return out[0]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_fifo_head_and_fifo_git_file_do_not_block(tmp_path):
    (tmp_path / "a" / ".git").mkdir(parents=True)
    os.mkfifo(tmp_path / "a" / ".git" / "HEAD")
    assert _label_within(tmp_path / "a") is None
    (tmp_path / "b").mkdir()
    os.mkfifo(tmp_path / "b" / ".git")
    assert _label_within(tmp_path / "b") is None
    (tmp_path / "c" / ".git").mkdir(parents=True)
    os.mkfifo(tmp_path / "c" / "fifo")
    (tmp_path / "c" / ".git" / "HEAD").symlink_to(tmp_path / "c" / "fifo")
    assert _label_within(tmp_path / "c") is None


@pytest.mark.skipif(not Path("/dev/zero").exists(), reason="needs /dev/zero")
def test_head_linked_to_a_device_gives_none(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").symlink_to("/dev/zero")
    assert _label_within(tmp_path) is None


def test_head_linked_to_a_regular_file_still_works(tmp_path):
    (tmp_path / "real").write_text("ref: refs/heads/linked\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").symlink_to(tmp_path / "real")
    assert branch_label(tmp_path) == "linked"


# -- directory labels --------------------------------------------------------------------

def test_equal_directory_names_use_the_parent_in_the_label(tmp_path):
    ps = [Project("app", _board(tmp_path / "a" / "app"), "app"),
          Project("app@a2", _board(tmp_path / "b" / "app"), "app"),
          Project("app@x", _board(tmp_path / "c" / "other"), "app")]
    result = checkouts(ps[0], ps)
    assert [c["dir"] for c in result] == ["a/app", "b/app", "other"]


def test_unique_directory_names_stay_plain(tmp_path):
    ps = [Project("app", _board(tmp_path / "a" / "one"), "app"), Project("app@t", _board(tmp_path / "b" / "two"), "app")]
    assert [c["dir"] for c in checkouts(ps[0], ps)] == ["one", "two"]


def test_root_list_uses_the_parent_label_for_equal_names(shared, tmp_path):
    registry, port = shared
    registry.register(board_with(tmp_path / "a" / "app", "project: app\n"))
    registry.register(board_with(tmp_path / "b" / "app", "project: app\n"))
    page = _call(port, "GET", "/")[1].decode()
    assert ">a/app<" in page and ">b/app<" in page
