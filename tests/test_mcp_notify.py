"""MCP board discovery, the inbox line and inbox notifications (design section 17)."""

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

from tackdown.board import Board
from tackdown.cli import main
from tackdown.errors import BadRequest, BoardError
from tackdown.mcp_server import (CHANNEL_INSTRUCTIONS, INBOX_URI, McpCore, Reporter, channel_params, inbox_line,
                                 no_board_text, root_paths, start_search)
from tackdown.store import init_board

needs_sdk = pytest.mark.skipif(importlib.util.find_spec("mcp") is None, reason="mcp extra not installed")

if importlib.util.find_spec("mcp") is not None:
    # Import the stdio client now: its default error log is bound to sys.stderr at import time, and
    # a later import under capsys would bind it to a capture object without a file descriptor.
    import mcp.client.stdio  # noqa: F401


def make_board(parent: Path, name: str = "Demo") -> Path:
    init_board(parent / "tackdown", name=name, prefix="DM", agents=["claude", "alpha"], default_agent="claude")
    return parent / "tackdown"


def poke(board_dir: Path, text: str = "@alpha look") -> str:
    """claude writes a note that reaches alpha's inbox; returns the item id."""
    board = Board(board_dir)
    card = board.add("x", actor="claude").card
    return f"{card.id}#{board.note(card.id, text, actor='claude').note.id}"


@pytest.fixture
def no_env(monkeypatch):
    for name in ("TACKDOWN_DIR", "CLAUDE_PROJECT_DIR"):
        monkeypatch.delenv(name, raising=False)
    return {}


# -- discovery ----------------------------------------------------------------

def test_start_search_order(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for d in (a, b, c):
        d.mkdir()
    board_a, board_b = make_board(a), make_board(b)
    assert start_search(str(board_a), {"TACKDOWN_DIR": str(board_b)}, c) == (board_a, [])
    assert start_search(None, {"TACKDOWN_DIR": str(board_b)}, a) == (board_b, [])
    assert start_search(None, {"CLAUDE_PROJECT_DIR": str(b)}, a / "sub") == (board_a, [str(a / "sub")])
    assert start_search(None, {"CLAUDE_PROJECT_DIR": str(b)}, c) == (board_b, [str(c), str(b)])
    assert start_search(None, {"CLAUDE_PROJECT_DIR": str(c)}, c) == (None, [str(c), str(c)])


def test_dir_or_env_without_a_board_is_an_error_at_start(tmp_path):
    with pytest.raises(BoardError, match="no board at"):
        start_search(str(tmp_path), {}, tmp_path)
    with pytest.raises(BoardError, match="no board at"):
        start_search(None, {"TACKDOWN_DIR": str(tmp_path)}, tmp_path)


def test_root_paths_use_file_uris_only(tmp_path):
    assert root_paths(["file:///srv/one", "https://example.com/x", "file:///srv/with%20space"]) == [
        Path("/srv/one"), Path("/srv/with space")]


def test_no_board_text_and_retry(tmp_path):
    cwd, project, root = tmp_path / "cwd", tmp_path / "project", tmp_path / "root"
    for d in (cwd, project, root):
        d.mkdir()
    core = McpCore("alpha", None, env={"CLAUDE_PROJECT_DIR": str(project)}, cwd=cwd)
    assert not core.resolve([root.as_uri()])
    expected = (f"no tackdown/board.md found from {cwd}, {project}, {root}; "
                'run "tackdown init" in the project to create a board')
    assert core.error == expected == no_board_text([str(cwd), str(project), str(root)])
    assert core.call("tackdown_status", {}) == (True, expected)
    make_board(root)
    assert core.resolve([root.as_uri()]) and core.board.store.root == root / "tackdown"
    is_error, text = core.call("tackdown_status", {})
    assert not is_error and "Inbox (0)" in text


@pytest.mark.parametrize("step", ["cwd", "project", "root"])
def test_each_deferred_step_finds_the_board(tmp_path, step):
    dirs = {name: tmp_path / name for name in ("cwd", "project", "root")}
    for d in dirs.values():
        d.mkdir()
    make_board(dirs[step])
    core = McpCore("alpha", None, env={"CLAUDE_PROJECT_DIR": str(dirs["project"])}, cwd=dirs["cwd"])
    assert core.resolve([dirs["root"].as_uri()])
    assert core.board.store.root == dirs[step] / "tackdown"


def test_actor_is_matched_when_the_board_is_resolved(tmp_path):
    core = McpCore("no body", None, env={}, cwd=tmp_path)       # no error before a board is found
    make_board(tmp_path)
    assert not core.resolve()
    assert "invalid name 'no body'" in core.error
    assert core.call("tackdown_list", {})[0] is True
    core.requested_actor = " Alpha "
    assert core.resolve() and core.actor == "alpha"
    with pytest.raises(BadRequest):
        McpCore("no body", tmp_path / "tackdown", env={}, cwd=tmp_path)  # found at start: error at start


def test_on_resolved_runs_once_when_the_board_is_resolved(tmp_path):
    seen = []
    core = McpCore("alpha", None, env={}, cwd=tmp_path, on_resolved=seen.append)
    assert not core.resolve() and seen == []
    make_board(tmp_path)
    assert core.resolve() and core.resolve()
    assert seen == [tmp_path / "tackdown"]


# -- command line ---------------------------------------------------------------

def test_cli_dir_without_a_board_fails_at_start(tmp_path, capsys, monkeypatch, no_env):
    from tackdown import mcp_server

    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: pytest.fail("served"))
    assert main(["--dir", str(tmp_path), "--as", "alpha", "mcp"]) != 0
    assert "no board at" in capsys.readouterr().err
    monkeypatch.setenv("TACKDOWN_DIR", str(tmp_path))
    assert main(["--as", "alpha", "mcp"]) != 0


def test_cli_starts_without_a_board_and_defers_serve(tmp_path, capsys, monkeypatch, no_env):
    from tackdown import cli, mcp_server

    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(cli, "_start_page_server", lambda d: pytest.fail("page server started at start"))
    assert main(["--as", "nobody", "mcp", "--serve", "--channel"]) == 0
    (board_dir, actor, _sdk), options = calls[0]
    assert board_dir is None and actor == "nobody"
    assert options["places"] == [str(tmp_path)] and options["channel"] is True
    assert options["on_resolved"] is not None
    out, err = capsys.readouterr()
    assert out == "" and err == ""


def test_cli_found_board_passes_no_deferred_serve(tmp_path, monkeypatch, no_env):
    from tackdown import cli, mcp_server

    make_board(tmp_path)
    calls, started = [], []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(cli, "_start_page_server", started.append)
    assert main(["--as", "alpha", "mcp", "--serve"]) == 0
    assert calls[0][0][0] == tmp_path / "tackdown" and calls[0][1]["on_resolved"] is None
    assert calls[0][1]["channel"] is False and started == [tmp_path / "tackdown"]


# -- inbox line -------------------------------------------------------------------

@pytest.fixture
def core(tmp_path):
    return McpCore("alpha", make_board(tmp_path), env={}, cwd=tmp_path)


def test_inbox_line_text():
    assert inbox_line([]) is None
    assert inbox_line(["DM-1#n1"]) == "Inbox: 1 new (DM-1#n1). Call tackdown_status to read them."
    ids = [f"DM-{i}#n1" for i in range(1, 13)]
    assert inbox_line(ids) == ("Inbox: 12 new (" + ", ".join(ids[:10]) + ", ...). "
                               "Call tackdown_status to read them.")


def test_line_follows_new_items_once(core):
    first = poke(core.board.store.root)
    is_error, text = core.call("tackdown_list", {})
    assert not is_error
    assert text.splitlines()[-1] == f"Inbox: 1 new ({first}). Call tackdown_status to read them."
    assert "Inbox:" not in core.call("tackdown_list", {})[1]
    second = poke(core.board.store.root)
    assert core.call("tackdown_list", {})[1].endswith(f"Inbox: 1 new ({second}). Call tackdown_status to read them.")


def test_status_shows_items_and_never_gets_the_line(core):
    item = poke(core.board.store.root)
    is_error, text = core.call("tackdown_status", {})
    assert not is_error and item in text and "Inbox: 1 new" not in text
    assert "Inbox:" not in core.call("tackdown_list", {})[1]
    poke(core.board.store.root)
    assert "new (" not in core.call("tackdown_status", {})[1]


def test_line_is_added_to_error_results(core):
    item = poke(core.board.store.root)
    is_error, text = core.call("tackdown_show", {"id": "DM-99"})
    assert is_error and text.splitlines()[0].startswith("no card DM-99")
    assert text.splitlines()[1] == f"Inbox: 1 new ({item}). Call tackdown_status to read them."


def test_more_than_ten_new_items(core):
    ids = [poke(core.board.store.root) for _ in range(12)]
    assert core.call("tackdown_list", {})[1].splitlines()[-1] == inbox_line(ids)
    assert ", ..." in inbox_line(ids)


# -- the check --------------------------------------------------------------------

def test_baseline_is_not_announced_and_one_announcement_per_check(tmp_path):
    board_dir = make_board(tmp_path)
    old = poke(board_dir)
    core = McpCore("alpha", board_dir, env={}, cwd=tmp_path)
    assert core.check() is None
    a, b = poke(board_dir), poke(board_dir)
    announcement = core.check()
    assert [i.id for i in announcement.items] == [a, b]
    assert core.check() is None
    params = announcement.channel_params
    assert params["meta"] == {"board": "Demo", "count": "2"}
    lines = params["content"].splitlines()
    assert len(lines) == 2 and lines[0].startswith(f"{a} from claude, ") and lines[0].endswith("| note: @alpha look")
    # the announcement does not mark items as shown; the baseline item is in the line too
    assert core.call("tackdown_list", {})[1].splitlines()[-1] == inbox_line([old, a, b])


def test_channel_params_shape():
    from tackdown.model import InboxItem

    params = channel_params("Demo", [InboxItem("DM-1#n2", "2026-12-08T10:00:00Z", "claude", True, "hello")])
    assert params == {"content": "DM-1#n2 from claude, 2026-12-08T10:00:00Z | hello",
                      "meta": {"board": "Demo", "count": "1"}}
    assert all(re.fullmatch(r"[A-Za-z0-9_]+", k) and isinstance(v, str) for k, v in params["meta"].items())


def test_failures_are_reported_once_and_never_fail_a_call(core, monkeypatch, capsys):
    store = core.board.store
    real = store.read_inbox

    def broken(name):
        raise OSError("disk gone")

    monkeypatch.setattr(store, "read_inbox", broken)
    assert core.check() is None and core.check() is None
    assert core.call("tackdown_list", {})[0] is False and core.call("tackdown_list", {})[0] is False
    err = capsys.readouterr().err.splitlines()
    assert err == ["tackdown: inbox check failed: OSError: disk gone",
                   "tackdown: inbox line failed: OSError: disk gone"]
    monkeypatch.setattr(store, "read_inbox", real)
    assert core.check() is None


def test_reporter_once_per_kind(capsys):
    report = Reporter()
    report("a", ValueError("x"))
    report("a", ValueError("y"))
    report("b", "plain")
    assert capsys.readouterr().err == "tackdown: a failed: ValueError: x\ntackdown: b failed: plain\n"


# -- SDK sessions ------------------------------------------------------------------

class _Recorder:
    """Write-stream wrapper that keeps every message the server sends, as wire JSON."""

    def __init__(self, inner, sent):
        self._inner, self._sent = inner, sent

    async def send(self, item):
        message = getattr(item, "message", None)
        if message is not None:
            self._sent.append(json.loads(message.model_dump_json(by_alias=True, exclude_none=True)))
        await self._inner.send(item)

    async def aclose(self):
        await self._inner.aclose()

    async def __aenter__(self):
        await self._inner.__aenter__()
        return self

    async def __aexit__(self, *exc):
        return await self._inner.__aexit__(*exc)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _session_run(core, scenario, *, channel=False, roots=None, interval=0.02, modern=False, sdk=None,
                 bindings=(), client_name=None, skill=True):
    """Run `scenario(session, init, sent, received)` against `run_session` over memory streams.

    `roots` is a list of URIs or a client roots callback. `modern` opens the connection with
    `server/discover` (protocol 2026-07-28) instead of `initialize`."""
    import anyio
    from mcp import ClientSession
    from mcp.shared.memory import create_client_server_memory_streams

    import mcp_types as types
    from tackdown.mcp_server import load_sdk, run_session

    sent, received = [], []

    async def handler(message):
        received.append(message)

    options = {"message_handler": handler, "notification_bindings": list(bindings)}
    if client_name is not None:
        options["client_info"] = types.Implementation(name=client_name, version="1.0")
    if callable(roots):
        options["list_roots_callback"] = roots
    elif roots is not None:
        async def list_roots(context):
            return types.ListRootsResult(roots=[types.Root(uri=uri) for uri in roots])
        options["list_roots_callback"] = list_roots

    async def main_task():
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            server_read, server_write = server_streams
            async with anyio.create_task_group() as group:
                group.start_soon(lambda: run_session(core, sdk or load_sdk(), server_read,
                                                     _Recorder(server_write, sent), channel=channel,
                                                     interval=interval, skill=skill))
                async with ClientSession(*client_streams, **options) as session:
                    init = await (session.discover() if modern else session.initialize())
                    result = await scenario(session, init, sent, received)
                group.cancel_scope.cancel()
        return result

    return anyio.run(main_task)


def _text(result):
    return "\n".join(c.text for c in result.content)


async def _wait_for(predicate, seconds=5.0):
    import anyio

    with anyio.fail_after(seconds):
        while not predicate():
            await anyio.sleep(0.01)


def _channel_messages(sent):
    return [m for m in sent if m.get("method") == "notifications/claude/channel"]


@needs_sdk
def test_resources_list_read_and_subscription(core):
    import anyio
    import mcp_types as types

    board_dir = core.board.store.root

    async def scenario(session, init, sent, received):
        assert init.capabilities.resources.subscribe is True
        assert init.capabilities.experimental is None and init.instructions is None
        listed = (await session.list_resources()).resources
        assert [(r.uri, r.name, r.mime_type) for r in listed] == [
            (INBOX_URI, "inbox", "text/plain"), ("skill://tackdown/SKILL.md", "tackdown", "text/markdown")]
        first = poke(board_dir)
        await _wait_for(lambda: first in (core.tracker._previous or ()))   # a check saw it; nobody subscribed
        await anyio.sleep(0.05)
        assert not [m for m in received if isinstance(m, types.ResourceUpdatedNotification)]
        read = await session.read_resource(INBOX_URI)
        assert read.contents[0].text.startswith("Inbox (1):") and first in read.contents[0].text
        await session.send_request(types.SubscribeRequest(params=types.SubscribeRequestParams(uri=INBOX_URI)),
                                   types.EmptyResult)
        second = poke(board_dir)
        await _wait_for(lambda: any(isinstance(m, types.ResourceUpdatedNotification) for m in received))
        updates = [m for m in sent if m.get("method") == "notifications/resources/updated"]
        assert updates == [{"jsonrpc": "2.0", "method": "notifications/resources/updated",
                            "params": {"uri": INBOX_URI}}]
        assert _channel_messages(sent) == []                  # no --channel
        listed = await session.call_tool("tackdown_list", {})   # reading did not mark items shown
        return _text(listed), first, second

    text, first, second = _session_run(core, scenario)
    assert text.splitlines()[-1] == inbox_line([first, second])


@needs_sdk
def test_channel_capability_instructions_and_wire_notification(core):
    from pydantic import BaseModel, ConfigDict

    board_dir = core.board.store.root

    class Params(BaseModel):
        model_config = ConfigDict(extra="forbid")
        content: str
        meta: dict[str, str]

    async def scenario(session, init, sent, received):
        assert init.capabilities.experimental == {"claude/channel": {}}
        assert init.instructions == CHANNEL_INSTRUCTIONS
        await session.call_tool("tackdown_status", {})
        item = poke(board_dir)
        await _wait_for(lambda: _channel_messages(sent))
        return item, list(sent)

    item, sent = _session_run(core, scenario, channel=True)
    messages = _channel_messages(sent)
    assert len(messages) == 1
    message = messages[0]
    assert set(message) == {"jsonrpc", "method", "params"}
    Params.model_validate(message["params"])
    assert message["params"]["meta"] == {"board": "Demo", "count": "1"}
    assert message["params"]["content"].startswith(f"{item} from claude, ")


@needs_sdk
def test_roots_resolve_the_board_on_the_first_tool_call(tmp_path, no_env):
    cwd, root = tmp_path / "cwd", tmp_path / "root"
    cwd.mkdir()
    root.mkdir()
    board_dir = make_board(root)
    core = McpCore("alpha", None, [str(cwd)], env={}, cwd=cwd)

    async def scenario(session, init, sent, received):
        await _wait_for(lambda: any(m.get("method") == "roots/list" for m in sent))   # asked after initialisation
        assert not core.resolved
        result = await session.call_tool("tackdown_status", {})
        return result

    result = _session_run(core, scenario, roots=[root.as_uri()])
    assert not result.is_error and core.board.store.root == board_dir


@needs_sdk
def test_no_board_error_then_retry_without_roots(tmp_path):
    core = McpCore("alpha", None, [str(tmp_path)], env={}, cwd=tmp_path)

    async def scenario(session, init, sent, received):
        failed = await session.call_tool("tackdown_list", {})
        make_board(tmp_path)
        ok = await session.call_tool("tackdown_list", {})
        assert not any(m.get("method") == "roots/list" for m in sent)
        return failed, ok

    failed, ok = _session_run(core, scenario)
    assert failed.is_error and _text(failed) == no_board_text([str(tmp_path)])
    assert not ok.is_error


@needs_sdk
def test_send_failure_is_logged_once_and_the_server_keeps_going(core, monkeypatch, capsys):
    import anyio
    import mcp_types as types
    from mcp.server.session import ServerSession

    async def refuse(self, uri):
        raise anyio.ClosedResourceError()

    monkeypatch.setattr(ServerSession, "send_resource_updated", refuse)
    board_dir = core.board.store.root

    async def scenario(session, init, sent, received):
        await session.send_request(types.SubscribeRequest(params=types.SubscribeRequestParams(uri=INBOX_URI)),
                                   types.EmptyResult)
        poke(board_dir)
        await _wait_for(lambda: _channel_messages(sent))
        poke(board_dir)
        await _wait_for(lambda: len(_channel_messages(sent)) == 2)
        return await session.call_tool("tackdown_list", {})

    result = _session_run(core, scenario, channel=True)
    assert not result.is_error and "Inbox: 2 new" in _text(result)
    assert capsys.readouterr().err == "tackdown: resource update failed: ClosedResourceError\n"


# -- end to end -----------------------------------------------------------------------

@needs_sdk
def test_stdio_end_to_end_inbox_line_and_notifications(tmp_path, state_dir):
    """A real `python -m tackdown mcp` found by its working directory, a note from another actor,
    the channel notification, the resource update and the inbox line. Uses the real 2-second check."""
    import anyio
    import mcp_types as types
    from mcp import ClientSession, StdioServerParameters, stdio_client
    from mcp.client import NotificationBinding
    from pydantic import BaseModel, ConfigDict

    project = tmp_path / "project"
    project.mkdir()
    board_dir = make_board(project)
    env = {k: v for k, v in os.environ.items() if k not in ("TACKDOWN_DIR", "CLAUDE_PROJECT_DIR")}
    env["TACKDOWN_STATE_DIR"] = str(state_dir)
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    params = StdioServerParameters(command=sys.executable, args=["-m", "tackdown", "mcp", "--as", "alpha", "--no-serve", "--channel"],
                                   env=env, cwd=str(project))

    class ChannelParams(BaseModel):
        model_config = ConfigDict(extra="forbid")
        content: str
        meta: dict[str, str]

    channel, updates, faults = [], [], []

    async def on_channel(p):
        channel.append(p)

    async def handler(message):
        if isinstance(message, Exception):
            faults.append(message)
        elif isinstance(message, types.ResourceUpdatedNotification):
            updates.append(message.params.uri)

    errlog = (tmp_path / "server.err").open("w")

    async def scenario():
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write, message_handler=handler, notification_bindings=[
                    NotificationBinding(method="notifications/claude/channel", params_type=ChannelParams,
                                        handler=on_channel)]) as session:
                init = await session.initialize()
                await session.send_request(
                    types.SubscribeRequest(params=types.SubscribeRequestParams(uri=INBOX_URI)), types.EmptyResult)
                status = await session.call_tool("tackdown_status", {})
                item = poke(board_dir)                     # another actor, through the Python API
                await _wait_for(lambda: channel and updates, seconds=15)
                listed = await session.call_tool("tackdown_list", {})
                return init, status, item, listed

    try:
        init, status, item, listed = anyio.run(scenario)
    finally:
        errlog.close()
    assert (tmp_path / "server.err").read_text() == ""
    assert init.capabilities.experimental == {"claude/channel": {}}
    assert not status.is_error and "Inbox (0)" in _text(status)
    assert updates == [INBOX_URI]
    assert len(channel) == 1 and channel[0].meta == {"board": "Demo", "count": "1"}
    assert channel[0].content.startswith(f"{item} from claude, ")
    assert _text(listed).splitlines()[-1] == f"Inbox: 1 new ({item}). Call tackdown_status to read them."
    assert faults == []                                    # nothing but protocol on standard output


class _ChannelParams:
    """Strict model of the channel notification params, built lazily (pydantic comes with the SDK)."""

    @staticmethod
    def model():
        from pydantic import BaseModel, ConfigDict

        class ChannelParams(BaseModel):
            model_config = ConfigDict(extra="forbid")
            content: str
            meta: dict[str, str]

        return ChannelParams


@needs_sdk
def test_roots_that_never_answer_do_not_hold_tool_calls(tmp_path):
    import time

    import anyio

    core = McpCore("alpha", None, [str(tmp_path)], env={}, cwd=tmp_path)

    async def never(context):
        await anyio.sleep(3600)

    async def scenario(session, init, sent, received):
        await _wait_for(lambda: any(m.get("method") == "roots/list" for m in sent))
        times = []
        for _ in range(4):
            begun = time.monotonic()
            result = await session.call_tool("tackdown_list", {})
            times.append(time.monotonic() - begun)
            assert result.is_error and _text(result) == no_board_text([str(tmp_path)])
        return times, [m for m in sent if m.get("method") == "roots/list"]

    times, asked = _session_run(core, scenario, roots=never)
    assert len(asked) == 1                                 # asked once after initialisation, never per call
    assert all(t < 1.0 for t in times), times


@needs_sdk
def test_roots_list_changed_asks_again(tmp_path):
    import mcp_types as types

    cwd, empty, root = tmp_path / "cwd", tmp_path / "empty", tmp_path / "root"
    for d in (cwd, empty, root):
        d.mkdir()
    board_dir = make_board(root)
    current = [empty.as_uri()]
    core = McpCore("alpha", None, [str(cwd)], env={}, cwd=cwd)

    async def list_roots(context):
        return types.ListRootsResult(roots=[types.Root(uri=uri) for uri in current])

    async def scenario(session, init, sent, received):
        def asked():
            return len([m for m in sent if m.get("method") == "roots/list"])

        await _wait_for(lambda: asked() == 1)
        failed = await session.call_tool("tackdown_list", {})
        current[:] = [root.as_uri()]
        await session.send_notification(types.RootsListChangedNotification())
        await _wait_for(lambda: asked() == 2)
        ok = await session.call_tool("tackdown_list", {})
        return failed, ok

    failed, ok = _session_run(core, scenario, roots=list_roots)
    assert failed.is_error and _text(failed) == no_board_text([str(cwd), str(empty)])
    assert not ok.is_error and core.board.store.root == board_dir


@needs_sdk
@pytest.mark.parametrize("channel", [True, False])
def test_modern_protocol_listen_and_channel(core, channel):
    """The 2026-07-28 per-request protocol: discover, subscriptions/listen, the channel notification."""
    import anyio
    from mcp.client import NotificationBinding
    from mcp.client.subscriptions import listen
    from mcp.shared.subscriptions import ResourceUpdated

    board_dir = core.board.store.root
    seen = []

    async def on_channel(params):
        seen.append(params)

    binding = NotificationBinding(method="notifications/claude/channel", params_type=_ChannelParams.model(),
                                  handler=on_channel)

    async def scenario(session, init, sent, received):
        assert session.protocol_version == "2026-07-28"
        assert init.capabilities.resources.subscribe is True
        assert init.capabilities.experimental == ({"claude/channel": {}} if channel else None)
        assert init.instructions == (CHANNEL_INSTRUCTIONS if channel else None)
        status = await session.call_tool("tackdown_status", {})
        assert not status.is_error
        events = []
        async with listen(session, resource_subscriptions=[INBOX_URI]) as subscription:
            item = poke(board_dir)
            with anyio.fail_after(5):
                async for event in subscription:
                    events.append(event)
                    break
            if channel:
                await _wait_for(lambda: seen)
            else:
                await anyio.sleep(0.1)
        listed = await session.call_tool("tackdown_list", {})
        return item, events, _text(listed), list(sent)

    item, events, listed, sent = _session_run(core, scenario, channel=channel, modern=True, bindings=[binding])
    assert events == [ResourceUpdated(INBOX_URI)]
    assert listed.splitlines()[-1] == inbox_line([item])
    channel_messages = _channel_messages(sent)
    if channel:
        assert len(channel_messages) == 1 and set(channel_messages[0]) == {"jsonrpc", "method", "params"}
        assert seen[0].meta == {"board": "Demo", "count": "1"} and seen[0].content.startswith(f"{item} from ")
    else:
        assert channel_messages == [] and seen == []


@needs_sdk
@pytest.mark.parametrize("channel", [True, False])
def test_handshake_protocol_declares_the_same(core, channel):
    async def scenario(session, init, sent, received):
        assert session.protocol_version != "2026-07-28"
        return init

    init = _session_run(core, scenario, channel=channel)
    assert init.capabilities.resources.subscribe is True
    assert init.capabilities.experimental == ({"claude/channel": {}} if channel else None)


@needs_sdk
def test_missing_sdk_part_turns_notifications_off(core, capsys):
    import anyio

    from tackdown.mcp_server import load_sdk

    sdk = load_sdk()

    class OldServer(sdk.Server):
        @property
        def add_notification_handler(self):
            raise AttributeError("'Server' object has no attribute 'add_notification_handler'")

    sdk.Server = OldServer
    board_dir = core.board.store.root

    async def scenario(session, init, sent, received):
        assert init.capabilities.experimental is None
        first = await session.call_tool("tackdown_status", {})
        item = poke(board_dir)
        await anyio.sleep(0.2)
        listed = await session.call_tool("tackdown_list", {})
        return first, item, listed, list(sent)

    first, item, listed, sent = _session_run(core, scenario, channel=True, sdk=sdk)
    assert not first.is_error and not listed.is_error
    assert _text(listed).splitlines()[-1] == inbox_line([item])
    assert [m for m in sent if "id" not in m] == []           # no notification of any kind
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and err.startswith("tackdown: notifications off: AttributeError: ")


@needs_sdk
def test_missing_optional_module_turns_notifications_off(core, capsys):
    from tackdown.mcp_server import load_sdk

    sdk = load_sdk()
    sdk.subscriptions = None

    async def scenario(session, init, sent, received):
        return await session.call_tool("tackdown_list", {})

    assert not _session_run(core, scenario, sdk=sdk).is_error
    assert capsys.readouterr().err.startswith("tackdown: notifications off: AttributeError: ")


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs POSIX permissions, not root")
def test_unreadable_place_is_skipped(tmp_path):
    locked, good = tmp_path / "locked", tmp_path / "good"
    (locked / "inner").mkdir(parents=True)
    good.mkdir()
    make_board(good)
    locked.chmod(0)
    try:
        core = McpCore("alpha", None, env={}, cwd=locked / "inner")
        assert core.resolve([(locked / "inner").as_uri(), good.as_uri()])
        assert core.board.store.root == good / "tackdown"
    finally:
        locked.chmod(0o755)


def test_failed_check_keeps_its_items_for_the_next_check(core, monkeypatch, capsys):
    store = core.board.store
    real = store.read_config
    item = poke(store.root)
    monkeypatch.setattr(store, "read_config", lambda: (_ for _ in ()).throw(OSError("board.md busy")))
    assert core.check() is None
    monkeypatch.setattr(store, "read_config", real)
    announcement = core.check()
    assert [i.id for i in announcement.items] == [item]
    assert capsys.readouterr().err == "tackdown: inbox check failed: OSError: board.md busy\n"


# -- fix round 2 ----------------------------------------------------------------------

def _rejecting_server(sdk, *, after: int = 0):
    """A Server whose get_capabilities rejects `experimental_capabilities` after `after` such calls."""

    class Changed(sdk.Server):
        calls = 0

        def get_capabilities(self, *args, **kwargs):
            if "experimental_capabilities" in kwargs:
                type(self).calls += 1
                if type(self).calls > after:
                    raise TypeError("get_capabilities() got an unexpected keyword argument 'experimental_capabilities'")
            return super().get_capabilities(*args, **kwargs)

    return Changed


@needs_sdk
@pytest.mark.parametrize("channel", [True, False])
def test_changed_capabilities_call_keeps_the_sdk_discover(core, channel, capsys):
    from tackdown.mcp_server import load_sdk

    sdk = load_sdk()
    sdk.Server = _rejecting_server(sdk)

    async def scenario(session, init, sent, received):
        assert session.protocol_version == "2026-07-28"
        assert init.capabilities.experimental is None and init.instructions is None
        assert init.capabilities.tools is not None
        return await session.call_tool("tackdown_list", {})

    result = _session_run(core, scenario, channel=channel, modern=True, sdk=sdk)
    assert not result.is_error
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and err.startswith("tackdown: notifications off: TypeError: ")


@needs_sdk
def test_discover_falls_back_to_the_sdk_result_and_withholds_the_channel(core, capsys):
    import anyio
    from mcp.client.subscriptions import listen

    from tackdown.mcp_server import load_sdk

    sdk = load_sdk()
    sdk.Server = _rejecting_server(sdk, after=1)          # the probe in setup passes, discover fails
    board_dir = core.board.store.root

    async def scenario(session, init, sent, received):
        assert session.protocol_version == "2026-07-28"
        assert init.capabilities.experimental is None
        assert init.capabilities.resources.subscribe is True
        await session.call_tool("tackdown_status", {})
        async with listen(session, resource_subscriptions=[INBOX_URI]) as subscription:
            poke(board_dir)
            with anyio.fail_after(5):
                async for event in subscription:
                    break
        await anyio.sleep(0.1)
        return list(sent)

    sent = _session_run(core, scenario, channel=True, modern=True, sdk=sdk)
    assert _channel_messages(sent) == []                  # not declared on this protocol, so not sent
    assert capsys.readouterr().err.startswith("tackdown: server/discover failed: TypeError: ")


@needs_sdk
@pytest.mark.parametrize("modern", [False, True])
def test_setup_failing_partway_leaves_nothing_registered(core, capsys, modern):
    import mcp_types as types
    from mcp.shared.exceptions import MCPError

    from tackdown.mcp_server import load_sdk

    sdk = load_sdk()

    class Partial(sdk.Server):
        def add_notification_handler(self, *args, **kwargs):
            raise RuntimeError("cannot register")

    sdk.Server = Partial

    async def scenario(session, init, sent, received):
        assert init.capabilities.experimental is None and init.instructions is None
        assert not (init.capabilities.resources and init.capabilities.resources.subscribe)
        if not modern:
            with pytest.raises(MCPError):
                await session.send_request(
                    types.SubscribeRequest(params=types.SubscribeRequestParams(uri=INBOX_URI)), types.EmptyResult)
        return await session.call_tool("tackdown_list", {})

    assert not _session_run(core, scenario, channel=True, modern=modern, sdk=sdk).is_error
    assert capsys.readouterr().err == "tackdown: notifications off: RuntimeError: cannot register\n"


@needs_sdk
def test_newest_roots_answer_wins(tmp_path):
    import anyio
    import mcp_types as types

    cwd, empty, root = tmp_path / "cwd", tmp_path / "empty", tmp_path / "root"
    for d in (cwd, empty, root):
        d.mkdir()
    board_dir = make_board(root)
    core = McpCore("alpha", None, [str(cwd)], env={}, cwd=cwd)
    release = anyio.Event()
    answers = []

    async def list_roots(context):
        answers.append(len(answers))
        if answers[-1] == 0:                       # the request after initialisation answers last, stale
            await release.wait()
            return types.ListRootsResult(roots=[types.Root(uri=empty.as_uri())])
        return types.ListRootsResult(roots=[types.Root(uri=root.as_uri())])

    async def scenario(session, init, sent, received):
        await _wait_for(lambda: len(answers) == 1)
        await session.send_notification(types.RootsListChangedNotification())
        await _wait_for(lambda: len(answers) == 2)
        await anyio.sleep(0.1)                     # the newer answer arrives
        release.set()
        await anyio.sleep(0.1)                     # then the older one
        return await session.call_tool("tackdown_list", {})

    result = _session_run(core, scenario, roots=list_roots)
    assert not result.is_error and core.board.store.root == board_dir


@needs_sdk
def test_roots_request_cut_off_by_shutdown_is_not_reported(tmp_path, capsys):
    import anyio

    core = McpCore("alpha", None, [str(tmp_path)], env={}, cwd=tmp_path)

    async def never(context):
        await anyio.sleep(3600)

    async def scenario(session, init, sent, received):
        await _wait_for(lambda: any(m.get("method") == "roots/list" for m in sent))

    _session_run(core, scenario, roots=never)
    assert capsys.readouterr().err == ""


# -- identity from the client (design 20.3) ------------------------------------------------------

def test_cli_starts_without_as_and_passes_no_identity(tmp_path, monkeypatch, no_env):
    from tackdown import cli, mcp_server

    calls = []
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(cli, "_start_page_server", lambda d: None)
    assert main(["mcp", "--no-serve"]) == 0
    assert calls[0][0][1] is None
    monkeypatch.setenv("TACKDOWN_AGENT", "gemini")
    assert main(["mcp", "--no-serve"]) == 0
    assert calls[1][0][1] == "gemini"


@needs_sdk
@pytest.mark.parametrize("modern", [False, True])
def test_client_name_becomes_the_agent(tmp_path, modern):
    board_dir = make_board(tmp_path)
    core = McpCore(None, board_dir, env={}, cwd=tmp_path)

    async def scenario(session, init, sent, received):
        return await session.call_tool("tackdown_add", {"title": "From codex"})

    result = _session_run(core, scenario, client_name="codex-mcp-client", modern=modern)
    assert not result.is_error and _text(result).startswith("Created DM-1")
    assert core.actor == "codex"
    assert Board(board_dir).store.read_config().agents == ["claude", "alpha", "codex"]


@needs_sdk
def test_identity_is_resolved_after_initialisation_and_notifications_start(tmp_path):
    board_dir = make_board(tmp_path)
    core = McpCore(None, board_dir, env={}, cwd=tmp_path)

    async def scenario(session, init, sent, received):
        await _wait_for(lambda: core.resolved)             # no tool call needed
        board = Board(board_dir)
        card = board.add("x", actor="alpha").card
        item = f"{card.id}#{board.note(card.id, '@claude look', actor='alpha').note.id}"
        await _wait_for(lambda: _channel_messages(sent))
        return item, list(sent)

    item, sent = _session_run(core, scenario, channel=True, client_name="claude-code")
    assert core.actor == "claude"
    assert _channel_messages(sent)[0]["params"]["content"].startswith(f"{item} from alpha, ")


@needs_sdk
@pytest.mark.parametrize("client_name", ["", "-client", "none", "All", "user", "x" * 41])
def test_unusable_client_name_fails_every_tool_call(tmp_path, client_name):
    board_dir = make_board(tmp_path)
    core = McpCore(None, board_dir, env={}, cwd=tmp_path)

    async def scenario(session, init, sent, received):
        first = await session.call_tool("tackdown_status", {})
        second = await session.call_tool("tackdown_list", {})
        return first, second

    for result in _session_run(core, scenario, client_name=client_name):
        assert result.is_error and _text(result) == 'no agent name: start the server with "tackdown mcp --as NAME"'
    assert Board(board_dir).store.read_config().agents == ["claude", "alpha"]


@needs_sdk
def test_as_wins_over_the_client_name(core):
    async def scenario(session, init, sent, received):
        return await session.call_tool("tackdown_status", {})

    assert not _session_run(core, scenario, client_name="codex-mcp-client").is_error
    assert core.actor == "alpha"
    assert core.board.store.read_config().agents == ["claude", "alpha"]


@needs_sdk
def test_stdio_without_as_uses_the_client_name(tmp_path):
    import anyio
    import mcp_types as types
    from mcp import ClientSession, StdioServerParameters, stdio_client

    board_dir = make_board(tmp_path)
    env = {k: v for k, v in os.environ.items() if k not in ("TACKDOWN_DIR", "CLAUDE_PROJECT_DIR", "TACKDOWN_AGENT")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src") + os.pathsep + env.get("PYTHONPATH", "")
    params = StdioServerParameters(command=sys.executable, env=env,
                                   args=["-m", "tackdown", "--dir", str(board_dir), "mcp", "--no-serve"])

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, client_info=types.Implementation(
                    name="gemini-cli-mcp-client", version="1.0")) as session:
                await session.initialize()
                return await session.call_tool("tackdown_add", {"title": "From gemini"})

    result = anyio.run(scenario)
    assert not result.is_error and _text(result).startswith("Created DM-1")
    assert Board(board_dir).store.read_config().agents == ["claude", "alpha", "gemini"]
    assert Board(board_dir).show("DM-1").title == "From gemini"
