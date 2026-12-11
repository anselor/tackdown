"""The tackdown skill over the MCP Skills extension (design 20.7)."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tackdown import frontmatter
from tackdown.cli import main
from tackdown.mcp_server import SKILLS_EXTENSION, McpCore
from tackdown.skill import SKILL_URI, skill_bytes, skill_entry
from test_mcp_notify import _session_run, _text, inbox_line, make_board, needs_sdk, poke

ROOT = Path(__file__).resolve().parents[1]
SKILL_FILE = ROOT / "skills" / "tackdown" / "SKILL.md"


@pytest.fixture
def core(tmp_path):
    return McpCore("alpha", make_board(tmp_path), env={}, cwd=tmp_path)


def _skills_request(method, params=None):
    import mcp_types as types

    class SkillsRequest(types.Request[dict | None, str]):
        pass

    return SkillsRequest(method=method, params=params)


async def _raw(session, method, params=None):
    from pydantic import TypeAdapter

    return await session.send_request(_skills_request(method, params), TypeAdapter(dict))


async def _read_skill(session):
    read = await session.read_resource(SKILL_URI)
    content = read.contents[0]
    return content.mime_type, content.text.encode("utf-8")


def _front(data: bytes) -> dict:
    return frontmatter.parse(data.decode("utf-8"))[0]


def test_skill_bytes_are_the_skill_file_and_the_entry_covers_them():
    data = skill_bytes()
    assert data == SKILL_FILE.read_bytes()
    entry = skill_entry(data)
    assert entry == {
        "uri": "skill://tackdown/SKILL.md",
        "frontmatter": {"name": "tackdown", "description": _front(data)["description"]},
        "resources": [{"uri": "skill://tackdown/SKILL.md",
                       "digest": "sha256:" + hashlib.sha256(data).hexdigest(), "size": len(data)}]}
    lines = data.decode("utf-8").split("\n")
    assert lines[1] == "name: tackdown" and lines[2] == "description: " + entry["frontmatter"]["description"]


def test_skill_entry_refuses_a_file_without_the_name():
    with pytest.raises(ValueError):
        skill_entry(b"---\nname: other\ndescription: x\n---\n")


@needs_sdk
def test_modern_connection_declares_lists_reads_and_describes_the_skill(core):
    from mcp import MCPError

    async def scenario(session, init, sent, received):
        assert init.capabilities.extensions == {SKILLS_EXTENSION: {}}
        assert init.capabilities.resources is not None
        listed = (await session.list_resources()).resources
        mime, data = await _read_skill(session)
        skills = await _raw(session, "skills/list", {})
        got = await _raw(session, "skills/get", {"uri": SKILL_URI})
        with pytest.raises(MCPError) as unknown:
            await _raw(session, "skills/get", {"uri": "skill://other/SKILL.md"})
        status = await session.call_tool("tackdown_status", {})
        return listed, mime, data, skills, got, unknown.value, status

    listed, mime, data, skills, got, unknown, status = _session_run(core, scenario, modern=True)
    skill = next(r for r in listed if r.uri == SKILL_URI)
    assert [r.uri for r in listed] == ["tackdown://inbox", SKILL_URI]
    assert (skill.name, skill.mime_type, skill.size) == ("tackdown", "text/markdown", len(data))
    assert mime == "text/markdown" and data == SKILL_FILE.read_bytes()
    assert (skills["resultType"], skills["ttlMs"], skills["cacheScope"]) == ("complete", 300000, "public")
    assert (got["resultType"], got["ttlMs"], got["cacheScope"]) == ("complete", 300000, "public")
    entry = skills["skills"][0]
    assert len(skills["skills"]) == 1 and got["skill"] == entry
    assert entry["uri"] == SKILL_URI and entry["frontmatter"] == _front(data)
    assert entry["resources"] == [{"uri": SKILL_URI, "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                                   "size": len(data)}]
    assert unknown.error.code == -32602
    assert not status.is_error


@needs_sdk
def test_handshake_connection_initialises_and_still_answers(core):
    async def scenario(session, init, sent, received):
        tools = (await session.list_tools()).tools
        skills = await _raw(session, "skills/list", {})
        mime, data = await _read_skill(session)
        status = await session.call_tool("tackdown_status", {})
        return init, tools, skills, data, status

    init, tools, skills, data, status = _session_run(core, scenario)
    assert init.protocol_version == "2025-11-25"
    assert init.capabilities.extensions is None      # SDK 2.3 drops `extensions` from a handshake-era result
    assert len(tools) == 7 and not status.is_error
    assert set(skills) == {"skills"} and skills["skills"][0]["resources"][0]["size"] == len(data)


@needs_sdk
def test_skill_is_published_without_board_or_identity(tmp_path):
    core = McpCore(None, None, [str(tmp_path)], env={}, cwd=tmp_path)

    async def scenario(session, init, sent, received):
        skills = await _raw(session, "skills/list", {})
        mime, data = await _read_skill(session)
        failed = await session.call_tool("tackdown_status", {})
        return skills, data, failed

    skills, data, failed = _session_run(core, scenario, modern=True, client_name="")
    assert skills["skills"][0]["uri"] == SKILL_URI and data == SKILL_FILE.read_bytes()
    assert failed.is_error


@needs_sdk
@pytest.mark.parametrize("modern", [False, True])
def test_no_skill_declares_and_lists_nothing(core, modern):
    from mcp import MCPError

    async def scenario(session, init, sent, received):
        listed = [r.uri for r in (await session.list_resources()).resources]
        with pytest.raises(MCPError) as missing:
            await _raw(session, "skills/list", {})
        with pytest.raises(MCPError) as unread:
            await session.read_resource(SKILL_URI)
        return init, listed, missing.value, unread.value

    init, listed, missing, unread = _session_run(core, scenario, modern=modern, skill=False)
    assert init.capabilities.extensions is None and listed == ["tackdown://inbox"]
    assert missing.error.code == -32601 and unread.error.code == -32602


@needs_sdk
def test_sdk_without_extensions_turns_publishing_off_and_keeps_the_rest(core, capsys):
    import anyio

    from tackdown.mcp_server import load_sdk

    sdk = load_sdk()

    class OldServer(sdk.Server):
        @property
        def extensions(self):
            return None

        @extensions.setter
        def extensions(self, value):
            pass

    sdk.Server = OldServer
    board_dir = core.board.store.root

    async def scenario(session, init, sent, received):
        listed = [r.uri for r in (await session.list_resources()).resources]
        first = await session.call_tool("tackdown_status", {})
        item = poke(board_dir)
        await anyio.sleep(0.2)
        done = await session.call_tool("tackdown_list", {})
        return init, listed, first, item, done, list(sent)

    init, listed, first, item, done, sent = _session_run(core, scenario, modern=True, channel=True, sdk=sdk)
    assert init.capabilities.extensions is None and listed == ["tackdown://inbox"]
    assert init.capabilities.experimental == {"claude/channel": {}}   # notifications are unaffected
    assert not first.is_error and _text(done).splitlines()[-1] == inbox_line([item])
    assert any(m.get("method") == "notifications/claude/channel" for m in sent)
    err = capsys.readouterr().err
    assert err == "tackdown: skill publishing off: AttributeError: Server.extensions is not available\n"


@needs_sdk
def test_unreadable_skill_file_turns_publishing_off(core, capsys, monkeypatch):
    from tackdown import mcp_server

    def unreadable():
        raise OSError("no SKILL.md")

    monkeypatch.setattr(mcp_server, "skill_bytes", unreadable)

    async def scenario(session, init, sent, received):
        listed = [r.uri for r in (await session.list_resources()).resources]
        status = await session.call_tool("tackdown_status", {})
        return init, listed, status

    init, listed, status = _session_run(core, scenario, modern=True)
    assert init.capabilities.extensions is None and listed == ["tackdown://inbox"] and not status.is_error
    assert capsys.readouterr().err == "tackdown: skill publishing off: OSError: no SKILL.md\n"


def test_cli_no_skill_option(cli_dir, monkeypatch):
    from tackdown import cli, mcp_server

    calls = []
    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: calls.append(k))
    monkeypatch.setattr(cli, "_start_page_server", lambda d: None)
    assert main(["--dir", cli_dir, "--as", "alpha", "mcp", "--no-serve"]) == 0
    assert main(["--dir", cli_dir, "--as", "alpha", "mcp", "--no-serve", "--no-skill"]) == 0
    assert [c["skill"] for c in calls] == [True, False]


@needs_sdk
@pytest.mark.parametrize("version", ["2025-06-18", "2025-11-25", "2026-07-28"])
def test_raw_stdio_on_each_protocol_revision(tmp_path, version):
    """JSON-RPC written by hand, for revisions the SDK client cannot negotiate."""
    board_dir = make_board(tmp_path)
    env = {k: v for k, v in os.environ.items() if k not in ("TACKDOWN_AGENT", "TACKDOWN_DIR")}
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen([sys.executable, "-m", "tackdown", "--dir", str(board_dir), "mcp", "--as", "alpha",
                             "--no-serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=env)
    modern = version == "2026-07-28"
    meta = {"io.modelcontextprotocol/protocolVersion": version,
            "io.modelcontextprotocol/clientInfo": {"name": "raw", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    sent = [0]

    def call(method, params=None):
        sent[0] += 1
        params = dict(params or {})
        if modern:
            params["_meta"] = meta
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": sent[0], "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        while True:
            message = json.loads(proc.stdout.readline())
            if message.get("id") == sent[0]:
                return message

    try:
        if modern:
            opened = call("server/discover")["result"]
        else:
            opened = call("initialize", {"protocolVersion": version, "capabilities": {},
                                         "clientInfo": {"name": "raw", "version": "1"}})["result"]
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            proc.stdin.flush()
        tools = call("tools/list")["result"]["tools"]
        status = call("tools/call", {"name": "tackdown_status", "arguments": {}})["result"]
        text = call("resources/read", {"uri": SKILL_URI})["result"]["contents"][0]["text"]
        listed = call("skills/list")["result"]
        unknown = call("skills/get", {"uri": "skill://nope/SKILL.md"})["error"]
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)
        err = proc.stderr.read()
        proc.stdout.close()
        proc.stderr.close()
    assert len(tools) == 7 and status["isError"] is False and err == ""
    assert opened["capabilities"].get("extensions") == ({SKILLS_EXTENSION: {}} if modern else None)
    data = text.encode("utf-8")
    assert data == SKILL_FILE.read_bytes()
    resource = listed["skills"][0]["resources"][0]
    assert resource == {"uri": SKILL_URI, "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                        "size": len(data)}
    assert ("resultType" in listed) is modern and unknown["code"] == -32602
