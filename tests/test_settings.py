"""Project settings in board.md: project, serve, channel (design section 18)."""

import re
import threading
from pathlib import Path

import pytest

from tackdown import mcp_server
from tackdown.board import Board
from tackdown.cli import main
from tackdown.errors import BoardError
from tackdown.mcp_server import LATE_CHANNEL_TEXT, McpCore, launch_settings
from tackdown.registry import Registry, wanted_name
from tackdown.server import RegistryProjects, SoloProjects, make_server
from tackdown.store import Store, init_board

BASE = """---
name: "Demo"
prefix: DM
human: user
agents: [claude, alpha]
default_agent: claude
commit: off
"""


def board_with(parent: Path, extra_lines: str = "", body: str = "Headline.\n") -> Path:
    root = parent / "tackdown"
    init_board(root, name="Demo", prefix="DM", agents=["claude", "alpha"], default_agent="claude")
    (root / "board.md").write_text(BASE + extra_lines + "---\n" + body, encoding="utf-8")
    return root


# -- keys -------------------------------------------------------------------------------

@pytest.mark.parametrize("lines, expected", [
    ("", (None, None, None)),
    ("project: my.proj_1-x\nserve: auto\nchannel: on\n", ("my.proj_1-x", "auto", "on")),
    ("serve: off\nchannel: off\n", (None, "off", "off")),
    (f"project: 9{'a' * 39}\n", ("9" + "a" * 39, None, None)),
    ("project: a\n", ("a", None, None)),
])
def test_valid_keys(tmp_path, lines, expected):
    config = Store(board_with(tmp_path, lines)).read_config()
    assert (config.project, config.serve, config.channel) == expected


@pytest.mark.parametrize("line, message", [
    ("serve: on", "board.md: invalid serve 'on': use off, auto"),
    ("serve: yes", "board.md: invalid serve 'yes': use off, auto"),
    ("channel: auto", "board.md: invalid channel 'auto': use off, on"),
    ("channel: [on]", "board.md: 'channel' must be a single value, got a list"),
    ("project: My", "board.md: invalid project 'My': use 1 to 40 characters from a-z 0-9 . _ -, "
                    "starting with a letter or digit"),
    ("project: -x", "board.md: invalid project '-x': use 1 to 40 characters from a-z 0-9 . _ -, "
                    "starting with a letter or digit"),
    ("project: a/b", "board.md: invalid project 'a/b': use 1 to 40 characters from a-z 0-9 . _ -, "
                     "starting with a letter or digit"),
    (f"project: {'a' * 41}", f"board.md: invalid project '{'a' * 41}': use 1 to 40 characters from "
                             "a-z 0-9 . _ -, starting with a letter or digit"),
])
def test_invalid_keys_name_file_key_and_values(tmp_path, capsys, line, message):
    root = board_with(tmp_path, line + "\n")
    with pytest.raises(BoardError) as info:
        Store(root).read_config()
    assert str(info.value) == message
    assert main(["--dir", str(root), "check"]) == 1
    assert capsys.readouterr().err == f"error: {message}\n"


def test_init_does_not_write_the_keys(tmp_path):
    root = tmp_path / "tackdown"
    init_board(root, name="Demo", prefix="DM", agents=["claude"], default_agent="claude")
    text = (root / "board.md").read_text()
    assert not re.search(r"^(project|serve|channel):", text, re.M)


# -- round trip ---------------------------------------------------------------------------

def test_board_without_the_keys_is_unchanged_by_writes(tmp_path):
    root = board_with(tmp_path)
    before = (root / "board.md").read_bytes()
    store = Store(root)
    store.write_config(store.read_config())
    board = Board(root)
    card = board.add("x", actor="claude").card
    board.note(card.id, "@alpha hi", actor="claude")
    board.milestone_add("M1", "First")
    assert (root / "board.md").read_bytes() == before


def test_board_with_the_keys_round_trips_in_write_order(tmp_path):
    root = board_with(tmp_path, "channel: on\nowner_note: kept\nproject: demo\nserve: auto\n")
    store = Store(root)
    store.write_config(store.read_config())
    text = (root / "board.md").read_text()
    keys = re.findall(r"^(\w+):", text.split("---")[1], re.M)
    assert keys == ["name", "prefix", "human", "agents", "default_agent", "commit",
                    "project", "serve", "channel", "owner_note"]
    again = (root / "board.md").read_bytes()
    store.write_config(store.read_config())
    assert (root / "board.md").read_bytes() == again
    config = store.read_config()
    assert (config.project, config.serve, config.channel, config.extra) == ("demo", "auto", "on",
                                                                          {"owner_note": "kept"})


# -- precedence ---------------------------------------------------------------------------

class _Cfg:
    def __init__(self, serve=None, channel=None):
        self.serve, self.channel = serve, channel


@pytest.mark.parametrize("flag", [True, False, None])
@pytest.mark.parametrize("value", ["auto", "off", None])
def test_serve_precedence(flag, value):
    expected = flag if flag is not None else value != "off"                   # absent: auto
    assert launch_settings(flag, None, _Cfg(serve=value))[0] is expected
    if flag is None:
        assert launch_settings(None, None, None)[0] is True                   # no board: default


@pytest.mark.parametrize("flag", [True, False, None])
@pytest.mark.parametrize("value", ["on", "off", None])
def test_channel_precedence(flag, value):
    expected = flag if flag is not None else value == "on"
    assert launch_settings(None, flag, _Cfg(channel=value))[1] is expected


@pytest.fixture
def launched(monkeypatch):
    from tackdown import cli

    calls, started = [], []
    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(cli, "_start_page_server", started.append)
    for name in ("TACKDOWN_DIR", "CLAUDE_PROJECT_DIR"):
        monkeypatch.delenv(name, raising=False)
    return calls, started


@pytest.mark.parametrize("flags, serve, channel", [
    ([], True, True),                                  # board.md: serve auto, channel on
    (["--no-serve"], False, True),
    (["--no-channel"], True, False),
    (["--no-serve", "--no-channel"], False, False),
    (["--serve", "--channel"], True, True),
])
def test_cli_uses_board_md_unless_an_option_is_given(tmp_path, launched, flags, serve, channel):
    calls, started = launched
    root = board_with(tmp_path, "serve: auto\nchannel: on\n")
    assert main(["--dir", str(root), "--as", "alpha", "mcp", *flags]) == 0
    assert calls[0][1]["channel"] is channel and calls[0][1]["on_resolved"] is None
    assert started == ([root] if serve else [])


@pytest.mark.parametrize("flags, serve, channel", [
    ([], True, False),
    (["--no-serve"], False, False),
    (["--serve", "--channel"], True, True),
])
def test_cli_defaults_without_keys(tmp_path, launched, flags, serve, channel):
    calls, started = launched
    root = board_with(tmp_path)
    assert main(["--dir", str(root), "--as", "alpha", "mcp", *flags]) == 0
    assert calls[0][1]["channel"] is channel and started == ([root] if serve else [])


@pytest.mark.parametrize("flags, serve", [
    ([], False),
    (["--no-serve"], False),
    (["--serve"], True),
])
def test_cli_serve_off_in_board_md(tmp_path, launched, flags, serve):
    calls, started = launched
    root = board_with(tmp_path, "serve: off\n")
    assert main(["--dir", str(root), "--as", "alpha", "mcp", *flags]) == 0
    assert started == ([root] if serve else [])


def test_serve_and_no_serve_together_is_an_error(tmp_path, launched, capsys):
    root = board_with(tmp_path)
    assert main(["--dir", str(root), "--as", "alpha", "mcp", "--serve", "--no-serve"]) == 2
    assert "not allowed with" in capsys.readouterr().err


@pytest.mark.parametrize("flags, serve, line", [
    ([], True, True),
    (["--no-serve"], False, True),
    (["--no-channel"], True, False),
    (["--channel"], True, False),
])
def test_late_board_reads_serve_and_cannot_turn_the_channel_on(tmp_path, launched, monkeypatch, capsys,
                                                               flags, serve, line):
    calls, started = launched
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    assert main(["--as", "alpha", "mcp", *flags]) == 0
    (board_dir, _, _), options = calls[0]
    assert board_dir is None and options["channel"] is (flags == ["--channel"])
    assert started == []
    project = tmp_path / "later"
    project.mkdir()
    root = board_with(project, "serve: auto\nchannel: on\n")
    core = McpCore("alpha", None, env={}, cwd=project, on_resolved=options["on_resolved"])
    assert core.resolve()
    assert started == ([root] if serve else [])
    err = capsys.readouterr().err
    assert err == (LATE_CHANNEL_TEXT + "\n" if line else "")


def test_late_channel_on_keeps_the_capability_off(tmp_path, launched, monkeypatch, capsys):
    """End to end over memory streams: the board is found on the first tool call, board.md says
    channel: on, the session started without the capability, and it stays off."""
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.shared.memory import create_client_server_memory_streams

    calls, started = launched
    monkeypatch.chdir(tmp_path)
    assert main(["--as", "alpha", "mcp"]) == 0
    (_, _, _), options = calls[0]
    root = board_with(tmp_path, "channel: on\n")
    core = McpCore("alpha", None, env={}, cwd=tmp_path, on_resolved=options["on_resolved"])

    async def scenario():
        async with create_client_server_memory_streams() as (client, server):
            async with anyio.create_task_group() as group:
                group.start_soon(lambda: mcp_server.run_session(core, mcp_server.load_sdk(), *server,
                                                                channel=options["channel"], interval=0.02))
                async with ClientSession(*client) as session:
                    init = await session.initialize()
                    result = await session.call_tool("tackdown_list", {})
                group.cancel_scope.cancel()
        return init, result

    init, result = anyio.run(scenario)
    assert init.capabilities.experimental is None and not result.is_error
    assert core.board.store.root == root
    assert capsys.readouterr().err == LATE_CHANNEL_TEXT + "\n"


def test_on_resolved_failure_is_reported_not_raised(tmp_path, capsys):
    board_with(tmp_path)

    def broken(found):
        raise OSError("gone")

    core = McpCore("alpha", None, env={}, cwd=tmp_path, on_resolved=broken)
    assert core.resolve()
    assert capsys.readouterr().err == "tackdown: board settings failed: OSError: gone\n"


# -- project name -------------------------------------------------------------------------

def _set_project(root: Path, value: str | None) -> None:
    lines = f"project: {value}\n" if value else ""
    (root / "board.md").write_text(BASE + lines + "---\n", encoding="utf-8")


def test_registration_uses_project_with_the_suffix_rule(tmp_path):
    a = board_with(tmp_path / "one", "project: shared\n")
    b = board_with(tmp_path / "two", "project: shared\n")
    c = board_with(tmp_path / "shared")
    registry = Registry()
    names = [registry.register(d).name for d in (a, b, c)]
    assert names[:2] == ["shared", "shared@two"] and names[2].startswith("shared@") and len(set(names)) == 3
    assert [registry.register(d).name for d in (a, b, c)] == names
    assert wanted_name(c) == "shared" and wanted_name(a) == "shared"


def test_registration_renames_when_the_key_changes(tmp_path):
    root = board_with(tmp_path / "Dir Name")
    other = board_with(tmp_path / "other", "project: alpha\n")
    registry = Registry()
    assert registry.register(root).name == "dir-name"
    assert registry.register(other).name == "alpha"
    _set_project(root, "beta")                                       # added
    assert registry.register(root).name == "beta"
    _set_project(root, "alpha")                                      # changed, to a taken name
    assert registry.register(root).name == "alpha@dir-name"
    assert registry.register(root).name == "alpha@dir-name"                 # stable
    _set_project(root, None)                                         # removed
    assert registry.register(root).name == "dir-name"
    assert sorted(p.name for p in registry.projects()) == ["alpha", "dir-name"]


def test_status_and_root_list_show_the_registered_name(tmp_path, capsys):
    import http.client

    a = board_with(tmp_path / "one", "project: first\n")
    b = board_with(tmp_path / "two")
    registry = Registry()
    registry.register(a)
    registry.register(b)
    assert main(["serve", "--status"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"^  first  ", out, re.M) and re.search(r"^  two  ", out, re.M)
    _set_project(b, "second")
    assert registry.register(b).name == "second"                     # renamed on the next registration
    server = make_server(RegistryProjects(registry), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("GET", "/")
        page = conn.getresponse().read().decode()
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
    assert "/p/first/" in page and "/p/second/" in page and "/p/two/" not in page


def test_solo_routes_use_project(tmp_path):
    import http.client
    import json

    root = board_with(tmp_path / "dirname", "project: named\n")
    assert SoloProjects(root).project.name == "named"
    assert SoloProjects(board_with(tmp_path / "plain")).project.name == "plain"
    server = make_server(SoloProjects(root), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("GET", "/p/named/api/board")
        response = conn.getresponse()
        body = json.loads(response.read())
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
    assert response.status == 200 and body["project"]["name"] == "named"


def _get(server, path):
    import http.client
    import json

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("GET", path)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
    return response.status, json.loads(raw)


def _break(root: Path, project: str | None = None) -> None:
    lines = f"project: {project}\n" if project else ""
    (root / "board.md").write_text(BASE.replace("commit: off", "commit: maybe") + lines + "---\n",
                                   encoding="utf-8")


def test_registered_project_with_a_broken_board_md_still_registers(tmp_path):
    root = board_with(tmp_path / "proj", "project: named\n")
    registry = Registry()
    assert registry.register(root).name == "named"
    _break(root)                                       # board.md error; the key is not readable either
    assert registry.register(root).name == "named"     # keeps its name, no error
    status, body = _get(make_server(RegistryProjects(registry), port=0), "/p/named/api/board")
    assert status >= 400 and "invalid commit 'maybe'" in body["error"]


def test_new_project_with_a_broken_board_md_registers_under_the_directory_name(tmp_path):
    root = board_with(tmp_path / "Fresh Dir")
    _break(root, "wanted")
    registry = Registry()
    assert registry.register(root).name == "fresh-dir"
    status, body = _get(make_server(RegistryProjects(registry), port=0), "/p/fresh-dir/api/board")
    assert status >= 400 and "invalid commit 'maybe'" in body["error"]


def test_board_md_that_cannot_be_read_does_not_block_registration(tmp_path, monkeypatch):
    root = board_with(tmp_path / "proj", "project: named\n")
    registry = Registry()
    assert registry.register(root).name == "named"

    def denied(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Store, "read_config", denied)
    assert registry.register(root).name == "named"                  # registered: keeps its name
    other = board_with(tmp_path / "Other Dir")
    assert registry.register(other).name == "other-dir"             # new: the directory name


@pytest.mark.parametrize("flags, extra, serve", [
    ([], "", True),
    ([], "serve: off\n", False),
    (["--no-serve"], "", False),
    (["--serve"], "serve: off\n", True),
])
def test_late_board_serve_default_is_auto(tmp_path, launched, monkeypatch, flags, extra, serve):
    calls, started = launched
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    assert main(["--as", "alpha", "mcp", *flags]) == 0
    project = tmp_path / "later"
    project.mkdir()
    root = board_with(project, extra)
    core = McpCore("alpha", None, env={}, cwd=project, on_resolved=calls[0][1]["on_resolved"])
    assert core.resolve()
    assert started == ([root] if serve else [])
