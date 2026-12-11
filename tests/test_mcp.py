import importlib.util
import json
import sys

import pytest

from tackdown.mcp_server import tool_schemas
from tackdown.ops import OPS


def test_schemas_are_flat_strings_only():
    schemas = tool_schemas()
    assert [s["name"] for s in schemas] == [f"tackdown_{o.name}" for o in OPS]
    for s in schemas:
        props = s["inputSchema"]["properties"]
        assert all(p["type"] == "string" and set(p) <= {"type", "description", "enum"} for p in props.values())
        assert s["inputSchema"]["type"] == "object" and len(s["description"]) <= 200
    edit = next(s for s in schemas if s["name"] == "tackdown_edit")
    assert edit["inputSchema"]["required"] == ["id"]
    assert edit["inputSchema"]["properties"]["state"]["enum"] == ["todo", "active", "blocked", "verify", "done"]
    assert len(json.dumps(schemas)) < 6000


@pytest.mark.skipif(importlib.util.find_spec("mcp") is None, reason="mcp extra not installed")
def test_stdio_round_trip(cli_dir):
    import anyio
    from mcp import ClientSession, StdioServerParameters, stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "tackdown", "--dir", cli_dir, "mcp", "--as", "alpha", "--no-serve"])

    def text(result):
        return "\n".join(c.text for c in result.content)

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = [t.name for t in (await session.list_tools()).tools]
                added = await session.call_tool("tackdown_add", {"title": "From MCP"})
                coerced = await session.call_tool("tackdown_list", {"count": 5, "mine": False})
                bad = await session.call_tool("tackdown_edit", {"id": "DM-99", "state": "active"})
                listed = await session.call_tool("tackdown_list", {})
                return names, added, coerced, bad, listed

    names, added, coerced, bad, listed = anyio.run(scenario)
    assert names == [f"tackdown_{o.name}" for o in OPS]
    assert not added.is_error and text(added).startswith("Created DM-")
    assert not coerced.is_error
    assert bad.is_error is True and "DM-" in text(bad) and "\n" not in text(bad).strip()
    assert "From MCP" in text(listed)


def test_serve_rejects_unknown_actor(cli_dir):
    from pathlib import Path

    from tackdown.errors import BadRequest
    from tackdown.mcp_server import serve

    with pytest.raises(BadRequest) as info:
        serve(Path(cli_dir), "nobody")
    assert "claude" in str(info.value) and "alpha" in str(info.value)


def test_handler_maps_errors_to_one_line(cli_dir):
    from pathlib import Path

    from tackdown.board import Board
    from tackdown.mcp_server import call_tool_text

    board = Board(Path(cli_dir))
    assert call_tool_text(board, "alpha", "tackdown_nope", {}) == (
        True, "unknown operation 'nope': use status, list, show, add, edit, note, ack")
    assert call_tool_text(board, "alpha", "other", {}) == (
        True, "unknown tool 'other': use tackdown_status, tackdown_list, tackdown_show, "
              "tackdown_add, tackdown_edit, tackdown_note, tackdown_ack")
    board.store = None  # forces an unexpected exception
    failed, message = call_tool_text(board, "alpha", "tackdown_status", {})
    assert failed and message.startswith("internal error: AttributeError: ") and "\n" not in message
