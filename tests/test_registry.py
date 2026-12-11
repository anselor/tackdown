"""The per-user project registry (design section 16.1)."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tackdown.errors import BoardError
from tackdown.registry import Project, Registry, project_name, state_dir
from tackdown.store import init_board


def _board(parent: Path) -> Path:
    root = parent / "tackdown"
    init_board(root, name=parent.name, prefix="TD", agents=["claude"], default_agent="claude")
    return root


# -- location ----------------------------------------------------------------------------

def test_state_dir_env_wins_on_every_platform(tmp_path):
    for platform in ("linux", "darwin", "win32"):
        assert state_dir({"TACKDOWN_STATE_DIR": str(tmp_path)}, platform) == tmp_path


def test_state_dir_per_platform(tmp_path):
    home = Path.home()
    assert state_dir({}, "linux") == home / ".local" / "state" / "tackdown"
    assert state_dir({"XDG_STATE_HOME": str(tmp_path)}, "linux") == tmp_path / "tackdown"
    assert state_dir({"XDG_STATE_HOME": "relative"}, "linux") == home / ".local" / "state" / "tackdown"
    assert state_dir({}, "darwin") == home / "Library" / "Application Support" / "tackdown"
    assert state_dir({"LOCALAPPDATA": str(tmp_path)}, "win32") == tmp_path / "tackdown"


def test_default_registry_uses_the_env_directory(state_dir):
    assert Registry().path == state_dir / "registry.json"


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_state_dir_is_created_user_only(tmp_path):
    registry = Registry(tmp_path / "deep" / "state")
    registry.register(_board(tmp_path / "proj"))
    assert (tmp_path / "deep" / "state").stat().st_mode & 0o777 == 0o700


# -- names -------------------------------------------------------------------------------

@pytest.mark.parametrize("parent,expected", [
    ("demo", "demo"), ("My Repo", "my-repo"), ("Ünïcode_x.1", "-n-code_x.1"),
    ("a/b", "b"), ("...", "project"), (".", None),
])
def test_project_name(tmp_path, parent, expected):
    if expected is None:          # "." resolves to tmp_path itself
        assert project_name(tmp_path / "." / "tackdown") == project_name(tmp_path / "tackdown")
        return
    assert project_name(tmp_path / parent / "tackdown") == expected


def test_later_directories_of_one_name_are_named_after_their_directory(tmp_path, state_dir):
    registry = Registry()
    dirs = [_board(tmp_path / f"r{i}" / "Site") for i in range(3)]
    assert [registry.register(d).name for d in dirs] == ["site", "site@r1", "site@r2"]
    assert registry.register(dirs[1]) == Project("site@r1", dirs[1].resolve(), "site")
    assert registry.register(str(dirs[2]) + "/.").name == "site@r2"
    data = json.loads((state_dir / "registry.json").read_text())
    assert data == {"server": None, "projects": [{"name": n, "dir": str(d.resolve()), "group": "site"}
                                                 for n, d in zip(["site", "site@r1", "site@r2"], dirs)]}


def test_stale_project_is_not_served_and_removed_by_the_next_write(tmp_path):
    registry = Registry()
    first, second = _board(tmp_path / "a" / "app"), _board(tmp_path / "b" / "app")
    registry.register(first)
    registry.register(second)
    (first / "board.md").unlink()
    assert [p.name for p in registry.projects()] == ["app@b"]
    assert len(registry.read()["projects"]) == 2           # a read does not write
    third = _board(tmp_path / "c" / "app")
    assert registry.register(third).name == "app"          # the stale name is free again
    assert [p["name"] for p in registry.read()["projects"]] == ["app@b", "app"]


def test_unregister(tmp_path):
    registry = Registry()
    board = _board(tmp_path / "proj")
    assert registry.unregister(board) is None
    registry.register(board)
    assert registry.unregister(board) == Project("proj", board.resolve())
    assert registry.projects() == []


@pytest.mark.parametrize("content", ["{not json", "[]", '"text"', "5", "null", "\udcff"])
def test_unparsable_registry_is_empty_and_kept_as_bad(tmp_path, state_dir, content):
    path = state_dir / "registry.json"
    raw = content.encode("utf-8", "surrogateescape")
    path.write_bytes(raw)
    registry = Registry()
    assert registry.read() == {"server": None, "projects": []} and registry.projects() == []
    registry.register(_board(tmp_path / "proj"))
    assert (state_dir / "registry.json.bad").read_bytes() == raw
    assert [p.name for p in registry.projects()] == ["proj"]


def test_unwritable_state_dir_is_a_board_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    board = _board(tmp_path / "proj")
    with pytest.raises(BoardError, match="cannot create the state directory"):
        Registry(blocker / "state").register(board)
    with pytest.raises(BoardError, match="is not a directory"):
        Registry(blocker).register(board)


def test_clear_server_only_clears_its_own_entry():
    registry = Registry()
    entry = {"pid": 10, "host": "127.0.0.1", "port": 1, "token": "t", "started": "2026-12-08T00:00:00Z"}
    registry.set_server(entry)
    registry.clear_server(11, "t")
    registry.clear_server(10, "other")
    assert registry.server() == entry
    registry.clear_server(10, "t")
    assert registry.server() is None


def test_concurrent_registration_from_many_processes(tmp_path, state_dir):
    dirs = [_board(tmp_path / f"w{i}" / "same") for i in range(8)]
    code = "import sys; from tackdown.registry import Registry; print(Registry().register(sys.argv[1]).name)"
    procs = [subprocess.Popen([sys.executable, "-c", code, str(d)], stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "PYTHONPATH": str(Path(__file__).parent.parent / "src")})
             for d in dirs]
    names = [p.communicate(timeout=60)[0].strip() for p in procs]
    assert all(p.returncode == 0 for p in procs)
    assert len(set(names)) == 8 and names.count("same") == 1
    assert all(n == "same" or re.fullmatch(r"same@w[0-7]", n) for n in names)
    registered = {p.dir: p.name for p in Registry().projects()}
    assert registered == {d.resolve(): n for d, n in zip(dirs, names)}


# -- lenient reading of a registry from another version ---------------------------------

_ENTRY = {"pid": 10, "host": "127.0.0.1", "port": 1, "token": "t", "started": "2026-12-08T00:00:00Z"}


def _write(state_dir, data):
    (state_dir / "registry.json").write_text(json.dumps(data))


def test_unknown_keys_are_kept_and_written_back(tmp_path, state_dir):
    old = _board(tmp_path / "old")
    _write(state_dir, {"version": 2, "server": {**_ENTRY, "url": "x"},
                       "projects": [{"name": "old", "dir": str(old.resolve()), "title": "Old"}]})
    registry = Registry()
    assert [p.name for p in registry.projects()] == ["old"] and registry.server()["url"] == "x"
    registry.register(_board(tmp_path / "new"))
    data = json.loads((state_dir / "registry.json").read_text())
    assert data["version"] == 2 and data["server"] == {**_ENTRY, "url": "x"}
    assert data["projects"][0] == {"name": "old", "dir": str(old.resolve()), "title": "Old"}
    assert [p["name"] for p in data["projects"]] == ["old", "new"]
    assert not (state_dir / "registry.json.bad").exists()


@pytest.mark.parametrize("bad", [5, "x", None, [], {"name": 1, "dir": "/x"}, {"name": "", "dir": "/x"},
                                 {"name": "a"}, {"name": "a", "dir": "relative/tackdown"}])
def test_only_invalid_project_entries_are_dropped(tmp_path, state_dir, bad):
    good = _board(tmp_path / "good")
    _write(state_dir, {"server": _ENTRY, "projects": [bad, {"name": "good", "dir": str(good.resolve())}]})
    registry = Registry()
    assert [p.name for p in registry.projects()] == ["good"] and registry.server() == _ENTRY
    registry.register(good)
    data = json.loads((state_dir / "registry.json").read_text())
    assert data == {"server": _ENTRY, "projects": [{"name": "good", "dir": str(good.resolve()), "group": "good"}]}


@pytest.mark.parametrize("server", [5, "x", [], {}, {**_ENTRY, "pid": "10"}, {**_ENTRY, "port": None},
                                    {k: v for k, v in _ENTRY.items() if k != "token"}])
def test_only_an_invalid_server_entry_is_nulled(tmp_path, state_dir, server):
    good = _board(tmp_path / "good")
    _write(state_dir, {"server": server, "projects": [{"name": "good", "dir": str(good.resolve())}]})
    registry = Registry()
    assert registry.server() is None and [p.name for p in registry.projects()] == ["good"]


def test_missing_or_wrong_projects_list_is_empty(tmp_path, state_dir):
    _write(state_dir, {"server": _ENTRY})
    assert Registry().read() == {"server": _ENTRY, "projects": []}
    _write(state_dir, {"server": _ENTRY, "projects": {"a": 1}})
    registry = Registry()
    assert registry.read()["projects"] == [] and registry.server() == _ENTRY
    registry.register(_board(tmp_path / "p"))
    assert not (state_dir / "registry.json.bad").exists()


def test_restore_server_only_fills_an_empty_entry():
    registry = Registry()
    registry.restore_server(_ENTRY)
    assert registry.server() == _ENTRY
    registry.restore_server({**_ENTRY, "pid": 11})
    assert registry.server() == _ENTRY


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_registry_file_is_owner_only_from_creation(tmp_path, state_dir, monkeypatch):
    import tackdown.registry as registries

    seen = []
    real_replace = os.replace

    def spy(src, dst):
        seen.append(os.stat(src).st_mode & 0o777)
        real_replace(src, dst)

    board = _board(tmp_path / "p")
    monkeypatch.setattr(registries.os, "replace", spy)
    Registry().register(board)
    assert seen == [0o600]
    assert (state_dir / "registry.json").stat().st_mode & 0o777 == 0o600


def test_restore_server_checks_current_under_the_lock():
    registry = Registry()
    registry.restore_server(_ENTRY, lambda: False)
    assert registry.server() is None


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="needs O_NOFOLLOW")
def test_registry_write_never_follows_a_planted_temp_link(tmp_path, state_dir):
    target = tmp_path / "elsewhere"
    target.write_text("untouched")
    (state_dir / f"registry.json.tmp-{os.getpid()}").symlink_to(target)
    leftover = state_dir / "registry.json"
    Registry().register(_board(tmp_path / "p"))
    assert target.read_text() == "untouched"
    assert not leftover.is_symlink() and leftover.stat().st_mode & 0o777 == 0o600
    assert not (state_dir / f"registry.json.tmp-{os.getpid()}").exists()


def test_registry_write_replaces_a_leftover_temp_file_with_a_wide_mode(tmp_path, state_dir):
    temp = state_dir / f"registry.json.tmp-{os.getpid()}"
    temp.write_text("old")
    os.chmod(temp, 0o644)
    Registry().register(_board(tmp_path / "p"))
    assert (state_dir / "registry.json").stat().st_mode & 0o777 == 0o600


def test_restore_uses_the_given_lock_timeout(state_dir):
    import time

    (state_dir / ".lock").write_text("held")
    begun = time.monotonic()
    with pytest.raises(BoardError, match="locked"):
        Registry().restore_server(_ENTRY, lock_timeout=0.3)
    assert time.monotonic() - begun < 2
