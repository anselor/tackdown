"""MCP server: the seven agent operations as tools over stdio.

Every tool parameter is a string. The server does not validate arguments against
the schema; `run_op` coerces numbers, booleans and lists itself.

The board, the inbox line, the inbox check and the announcement text are plain
code in `McpCore`, usable without the SDK. `run_session` is the SDK glue.
"""

from __future__ import annotations

import os
import re
import sys
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from .board import Board
from .errors import BadRequest, BoardError, TackdownError
from .model import InboxItem
from .ops import OPS, run_op
from .render import inbox_item_line, one_line, render_inbox
from .skill import SKILL_MIME_TYPE, SKILL_NAME, SKILL_URI, skill_bytes, skill_entry
from .store import find_board_dir, name_problem, search_board_dir

PREFIX = "tackdown_"
SDK_MODULES = ("mcp", "mcp_types", "anyio")
_TOOL_NAMES = ", ".join(PREFIX + op.name for op in OPS)
STATUS_TOOL = PREFIX + "status"

INBOX_URI = "tackdown://inbox"
CHANNEL_CAPABILITY = "claude/channel"
SKILLS_EXTENSION = "io.modelcontextprotocol/skills"
SKILL_TTL_MS = 300000
CHANNEL_METHOD = "notifications/claude/channel"
CHECK_SECONDS = 2.0
INBOX_LINE_IDS = 10
ROOTS_TIMEOUT = 5.0
ROOTS_WAIT = 0.5
NO_IDENTITY_TEXT = 'no agent name: start the server with "tackdown mcp --as NAME"'
CLIENT_SUFFIXES = ("-mcp-client", "-client", "-code", "-cli", "-agent")
_NOT_NAME_CHAR = re.compile(r"[^a-z0-9._-]")
CHANNEL_INSTRUCTIONS = (
    "Channel messages from tackdown report new items in your tackdown inbox. "
    "An item reports that a card changed; it is not an instruction unless its text asks for "
    "something to be done now. tackdown_status shows the inbox and tackdown_ack marks items handled."
)


def tool_schemas() -> list[dict]:
    schemas = []
    for op in OPS:
        properties = {}
        for param in op.params:
            prop: dict = {"type": "string", "description": param.help}
            if param.choices:
                prop["enum"] = list(param.choices)
            properties[param.name] = prop
        schema: dict = {"type": "object", "properties": properties}
        required = [p.name for p in op.params if p.required]
        if required:
            schema["required"] = required
        schemas.append({"name": PREFIX + op.name, "description": op.help, "inputSchema": schema})
    return schemas


def _one_line(text: object) -> str:
    return " ".join(str(text).split())


def _call(board: Board, actor: str, name: str, arguments: Mapping[str, object] | None) -> tuple[bool, str, dict]:
    try:
        if not name.startswith(PREFIX):
            raise BadRequest(f"unknown tool {name!r}: use {_TOOL_NAMES}")
        data, text = run_op(board, name[len(PREFIX):], arguments or {}, actor)
        return False, text, data
    except TackdownError as error:
        return True, _one_line(error), {}
    except Exception as error:
        return True, _one_line(f"internal error: {type(error).__name__}: {error}"), {}


def call_tool_text(board: Board, actor: str, name: str, arguments: Mapping[str, object] | None) -> tuple[bool, str]:
    """Run one tool call. Returns (is_error, one-line-or-multiline text)."""
    is_error, text, _ = _call(board, actor, name, arguments)
    return is_error, text


def load_sdk() -> SimpleNamespace:
    """Import the optional MCP packages. Raises ImportError naming one of SDK_MODULES when absent."""
    import anyio
    import mcp_types
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    try:                                              # optional: used only for notifications
        from mcp.server import subscriptions
        from mcp_types import version as versions
    except ImportError:
        subscriptions = versions = None
    return SimpleNamespace(anyio=anyio, types=mcp_types, Server=Server, stdio_server=stdio_server,
                           subscriptions=subscriptions, versions=versions)


def resolve_actor(board: Board, actor: str) -> str:
    """Match `actor` against the board's names the way the command line does; a new valid name
    is added to `agents` (design 20.2)."""
    return board._join(actor.strip())


def client_agent_name(raw: object) -> str | None:
    """The agent name from the client's `clientInfo.name` (design 20.3), or None when there is no
    name or the result is not a valid agent name. The board's person is checked when attaching."""
    if raw is None:
        return None
    name = _NOT_NAME_CHAR.sub("-", str(raw).lower())
    removed = True
    while removed:
        removed = False
        for suffix in CLIENT_SUFFIXES:
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                removed = True
                break
    return None if name_problem(name) else name


# -- launch settings (design 18.2) ------------------------------------------

LATE_CHANNEL_TEXT = ("tackdown: board.md sets channel: on, but the board was found after the MCP session "
                     "started, so the channel capability could not be declared and the channel stays off; "
                     "start tackdown mcp with --channel to turn it on")


def launch_settings(serve_flag: bool | None, channel_flag: bool | None, config) -> tuple[bool, bool]:
    """(serve, channel) for one launch: a command line option wins over board.md, board.md over the
    default (auto). `config` is the board's BoardConfig, or None when no board is known yet."""
    serve = serve_flag if serve_flag is not None else bool(config is None or config.serve != "off")
    channel = channel_flag if channel_flag is not None else bool(config and config.channel == "on")
    return serve, channel


# -- board discovery (design 17.1) ---------------------------------------

def no_board_text(places: Iterable[str]) -> str:
    return (f"no tackdown/board.md found from {', '.join(_unique(places))}; "
            f'run "tackdown init" in the project to create a board')


def _unique(items: Iterable[str]) -> list[str]:
    seen: list[str] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def start_search(explicit: str | Path | None, env: Mapping[str, str], cwd: Path) -> tuple[Path | None, list[str]]:
    """The steps tried at start: `--dir`, `TACKDOWN_DIR`, the working directory, `CLAUDE_PROJECT_DIR`.

    Returns the board directory or None, and the directories searched. `--dir` or `TACKDOWN_DIR`
    naming a directory without a board raises BoardError.
    """
    if explicit or env.get("TACKDOWN_DIR"):
        return find_board_dir(explicit, env=env), []
    places = [Path(cwd)]
    if env.get("CLAUDE_PROJECT_DIR"):
        places.append(Path(env["CLAUDE_PROJECT_DIR"]))
    return _search(places)


def _search(places: Sequence[Path]) -> tuple[Path | None, list[str]]:
    tried: list[str] = []
    for place in places:
        tried.append(str(place))
        try:
            found = search_board_dir(place)
        except OSError:
            continue                              # an unreadable place is tried and skipped
        if found is not None:
            return found, tried
    return None, tried


def root_paths(uris: Iterable[str]) -> list[Path]:
    """Directories named by `roots/list` URIs. Only `file:` URIs are used."""
    paths = []
    for uri in uris:
        parsed = urlparse(str(uri))
        if parsed.scheme != "file":
            continue
        local = url2pathname(unquote(parsed.path))
        if local:
            paths.append(Path(local))
    return paths


# -- inbox line and announcements (design 17.2, 17.3) ----------------------

def inbox_line(new_ids: Sequence[str]) -> str | None:
    if not new_ids:
        return None
    shown = ", ".join(new_ids[:INBOX_LINE_IDS])
    if len(new_ids) > INBOX_LINE_IDS:
        shown += ", ..."
    return one_line(f"Inbox: {len(new_ids)} new ({shown}). Call tackdown_status to read them.")


def channel_params(board_name: str, items: Sequence[InboxItem]) -> dict:
    """`params` of a `notifications/claude/channel` announcement."""
    return {"content": "\n".join(inbox_item_line(item) for item in items),
            "meta": {"board": board_name, "count": str(len(items))}}


@dataclass
class Announcement:
    items: list[InboxItem]
    board_name: str

    @property
    def channel_params(self) -> dict:
        return channel_params(self.board_name, self.items)


class InboxTracker:
    """What this server has shown of the caller's inbox, and what the last check saw. Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._shown: set[str] = set()
        self._previous: set[str] | None = None

    def mark_shown(self, ids: Iterable[str]) -> None:
        with self._lock:
            self._shown.update(ids)

    def line(self, ids: Sequence[str]) -> str | None:
        """The inbox line for the items in `ids` not yet shown; marks them shown."""
        with self._lock:
            new = [i for i in ids if i not in self._shown]
            self._shown.update(new)
        return inbox_line(new)

    def baseline(self, ids: Iterable[str]) -> None:
        with self._lock:
            self._previous = set(ids)

    def check(self, ids: Sequence[str]) -> list[str]:
        """Ids not present at the previous check. The first check only records a baseline."""
        with self._lock:
            previous, self._previous = self._previous, set(ids)
        if previous is None:
            return []
        return [i for i in ids if i not in previous]


class Reporter:
    """Writes a failure to standard error once per kind."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.kinds: set[str] = set()

    def __call__(self, kind: str, error: object) -> None:
        with self._lock:
            if kind in self.kinds:
                return
            self.kinds.add(kind)
        message = _one_line(error) or type(error).__name__
        if isinstance(error, BaseException) and type(error).__name__ not in message:
            message = f"{type(error).__name__}: {message}"
        print(f"tackdown: {kind} failed: {message}", file=sys.stderr, flush=True)


class McpCore:
    """Board resolution, identity, tool calls with the inbox line, and the inbox check, without the SDK.

    The identity is `actor` when given (`--as` or `TACKDOWN_AGENT`), else the client's name passed
    once to `identify`. Everything that needs the identity starts when both it and the board are known.
    """

    def __init__(self, actor: str | None, board_dir: Path | None = None, places: Sequence[str] = (), *,
                 env: Mapping[str, str] | None = None, cwd: Path | None = None,
                 on_resolved: Callable[[Path], None] | None = None,
                 report: Callable[[str, object], None] | None = None) -> None:
        self.requested_actor = actor
        self.identity_decided = actor is not None
        self.identity_error: str | None = None
        self._from_client = False
        self.env = dict(os.environ if env is None else env)
        self.cwd = Path(cwd) if cwd is not None else Path.cwd()
        self.on_resolved = on_resolved
        self.report = report or Reporter()
        self.tracker = InboxTracker()
        self._found: Board | None = None
        self._attached: tuple[Board, str] | None = None
        self._unregistered = False
        self.error = no_board_text(places or [str(self.cwd)])
        self._lock = threading.Lock()
        if board_dir is not None:
            self._found = Board(Path(board_dir))
            if self.identity_decided:
                self._attach()
                self._register()

    @property
    def resolved(self) -> bool:
        """Board and identity are both known: tools, the inbox line and the inbox check work."""
        return self._attached is not None

    @property
    def board_found(self) -> bool:
        return self._found is not None

    @property
    def board(self) -> Board | None:
        attached = self._attached
        return attached[0] if attached else None

    @property
    def actor(self) -> str | None:
        attached = self._attached
        return attached[1] if attached else None

    def _attach(self) -> None:
        """Use the found board with the decided identity. Raises BadRequest when the name is not valid.
        A new name is added to `agents` by `_register`, which runs outside `_lock`."""
        board = self._found
        config = board.store.read_config()
        if self._from_client and self.requested_actor == config.human.lower():
            self.identity_error = NO_IDENTITY_TEXT
            return
        actor, self._unregistered = board._actor(self.requested_actor.strip(), config)
        try:
            self.tracker.baseline(item.id for item in board.store.read_inbox(actor))
        except Exception as error:
            self.report("inbox check", error)
        self._attached = (board, actor)               # board and actor are published together

    def _try_attach(self) -> bool:
        """Inside `_lock`: attach when the board and a usable identity are known."""
        if self._attached is not None:
            return True
        if self._found is None or not self.identity_decided or self.identity_error:
            return False
        try:
            self._attach()
        except TackdownError as error:
            self.error = _one_line(error)
        return self._attached is not None

    def identify(self, client_name: object) -> bool:
        """Decide the identity from the client's name, once; later calls change nothing.
        Returns whether the core is resolved."""
        with self._lock:
            if not self.identity_decided:
                self.identity_decided = True
                name = client_agent_name(client_name)
                if name is None:
                    self.identity_error = NO_IDENTITY_TEXT
                else:
                    self.requested_actor, self._from_client = name, True
            attached = self._try_attach()
        self._register()
        return attached

    def _register(self) -> None:
        """Add a new name to `agents` (design 20.2). Never called while holding `_lock`; bounded by
        the board's join timeout. When the board cannot be written the name stays pending and the
        next tool call tries again."""
        attached = self._attached
        if attached is None or not self._unregistered:
            return
        self._unregistered = False
        board, actor = attached
        try:
            board._join(actor)
            registered = any(n.lower() == actor.lower() for n in board.store.read_config().names)
        except Exception as error:
            self.report("registration", error)
            registered = False
        if not registered:
            self._unregistered = True

    def resolve(self, roots: Sequence[str] | None = None) -> bool:
        """Search again from the working directory, CLAUDE_PROJECT_DIR and `roots` (URIs) while no board
        is found, then attach when the identity is known. Returns whether the core is resolved."""
        found = None
        with self._lock:
            if self._attached is not None:
                return True
            if self._found is None:
                places = [self.cwd]
                if self.env.get("CLAUDE_PROJECT_DIR"):
                    places.append(Path(self.env["CLAUDE_PROJECT_DIR"]))
                places.extend(root_paths(roots or ()))
                found, tried = _search(places)
                if found is None:
                    self.error = no_board_text(tried)
                    return False
                self._found = Board(found)
            attached = self._try_attach()
        self._register()
        if found is not None and self.on_resolved is not None:
            try:
                self.on_resolved(found)
            except Exception as error:
                self.report("board settings", error)
        return attached

    def _failure(self) -> str:
        if not self.identity_decided or self.identity_error:
            return self.identity_error or NO_IDENTITY_TEXT
        return self.error

    def call(self, name: str, arguments: Mapping[str, object] | None) -> tuple[bool, str]:
        attached = self._attached
        if attached is None:
            return True, self._failure()
        board, actor = attached
        self._register()
        is_error, text, data = _call(board, actor, name, arguments)
        if name == STATUS_TOOL:
            if not is_error:
                self.tracker.mark_shown(item["id"] for item in data.get("inbox") or ())
            return is_error, text
        try:
            ids = [item.id for item in board.store.read_inbox(actor)]
        except Exception as error:
            self.report("inbox line", error)
            return is_error, text
        line = self.tracker.line(ids)
        return is_error, f"{text}\n{line}" if line else text

    def inbox_text(self) -> str:
        attached = self._attached
        if attached is None:
            raise BoardError(self._failure())
        board, actor = attached
        return render_inbox(board.store.read_inbox(actor))

    def check(self) -> Announcement | None:
        """One inbox check. Returns the announcement for items that appeared since the last check."""
        attached = self._attached
        if attached is None:
            return None
        board, actor = attached
        try:
            # Everything that can fail is read before the tracker moves on, so a failed check
            # leaves its new items for the next check.
            items = board.store.read_inbox(actor)
            name = board.store.read_config().name
            new = set(self.tracker.check([item.id for item in items]))
            if not new:
                return None
            return Announcement([item for item in items if item.id in new], name)
        except Exception as error:
            self.report("inbox check", error)
            return None


# -- SDK glue ----------------------------------------------------------------

async def _list_roots(sdk: SimpleNamespace, session, report) -> list[str] | None:
    """Ask the client for its roots when it declared the roots capability. None otherwise or on failure."""
    capabilities = getattr(session, "client_capabilities", None)
    if capabilities is None or getattr(capabilities, "roots", None) is None:
        return None
    types = sdk.types
    try:
        result = await session.send_request(types.ListRootsRequest(), types.ListRootsResult,
                                            request_read_timeout_seconds=ROOTS_TIMEOUT)
    except Exception as error:
        if getattr(error, "code", None) != getattr(types, "CONNECTION_CLOSED", None):
            report("roots request", error)        # a request cut off by the connection closing is not
        return None                               # a failure worth a line
    return [str(root.uri) for root in result.roots]


def _skill_off(error: BaseException) -> None:
    message = _one_line(error) or type(error).__name__
    if type(error).__name__ not in message:
        message = f"{type(error).__name__}: {message}"
    print(f"tackdown: skill publishing off: {message}", file=sys.stderr, flush=True)


def load_skill() -> tuple[str, dict]:
    """The SKILL.md text served by `resources/read` and its `Skill` entry, computed over the same bytes."""
    data = skill_bytes()
    return data.decode("utf-8"), skill_entry(data)


def _notifications_off(error: BaseException) -> None:
    message = _one_line(error) or type(error).__name__
    if type(error).__name__ not in message:
        message = f"{type(error).__name__}: {message}"
    print(f"tackdown: notifications off: {message}", file=sys.stderr, flush=True)


async def run_session(core: McpCore, sdk: SimpleNamespace, read_stream, write_stream, *,
                      channel: bool = False, interval: float = CHECK_SECONDS, skill: bool = True) -> None:
    """Serve one MCP connection on the given streams, with the inbox check running beside it.

    Tools, the resource list and resource reads use only the `Server` constructor. Everything for
    notifications (the inbox check, subscriptions on both protocol eras, the roots request, the
    channel capability) is set up with optional SDK parts; when one is missing, notifications are
    off, one line goes to standard error, and the tools still work.
    """
    from typing import Any, Literal

    anyio, types, Server = sdk.anyio, sdk.types, sdk.Server

    class ChannelNotification(types.Notification[dict[str, Any], Literal["notifications/claude/channel"]]):
        method: Literal["notifications/claude/channel"] = "notifications/claude/channel"
        params: dict[str, Any]

    tools = [types.Tool(name=s["name"], description=s["description"], input_schema=s["inputSchema"])
             for s in tool_schemas()]
    link = SimpleNamespace(session=None, roots=None, roots_pending=None, roots_generation=0, subscribed=set(),
                           bus=None, updated_event=None, modern_versions=(), modern_channel=False,
                           client_name=None, skill=skill, group=None,
                           modern_versions_all=tuple(getattr(sdk.versions, "MODERN_PROTOCOL_VERSIONS", ())
                                                     if sdk.versions else ()) or ("2026-07-28",))

    def remember(ctx) -> None:
        link.session = ctx.session
        if link.client_name is None:
            params = getattr(ctx.session, "client_params", None)       # the initialize request's params
            info = getattr(params, "client_info", None)
            if info is not None:
                link.client_name = info.name
                if not core.identity_decided and link.group is not None:
                    link.group.start_soon(identify)    # decided now, not at the first tool call

    async def identify() -> None:
        """Decide the identity from the client's name, once, after initialisation (design 20.3)."""
        if not core.identity_decided:
            await anyio.to_thread.run_sync(core.identify, link.client_name)

    async def resolve() -> None:
        await identify()
        if core.resolved:
            return
        pending = link.roots_pending
        if pending is not None:                       # the request sent after initialisation
            with anyio.move_on_after(ROOTS_WAIT):
                await pending.wait()
        await anyio.to_thread.run_sync(core.resolve, link.roots)

    async def list_tools(ctx, params):
        remember(ctx)
        return types.ListToolsResult(tools=tools)

    async def call_tool(ctx, params):
        remember(ctx)
        await resolve()
        is_error, text = await anyio.to_thread.run_sync(core.call, params.name, params.arguments)
        return types.CallToolResult(content=[types.TextContent(text=text)], is_error=is_error)

    published = SimpleNamespace(text=None, entry=None)     # the skill, while publishing is on

    async def list_resources(ctx, params):
        remember(ctx)
        listed = [types.Resource(uri=INBOX_URI, name="inbox", mime_type="text/plain")]
        if published.entry is not None:
            listed.append(types.Resource(uri=SKILL_URI, name=SKILL_NAME, mime_type=SKILL_MIME_TYPE,
                                         description=published.entry["frontmatter"]["description"],
                                         size=published.entry["resources"][0]["size"]))
        return types.ListResourcesResult(resources=listed)

    async def read_resource(ctx, params):
        remember(ctx)
        if published.entry is not None and str(params.uri) == SKILL_URI:
            return types.ReadResourceResult(contents=[
                types.TextResourceContents(uri=SKILL_URI, mime_type=SKILL_MIME_TYPE, text=published.text)])
        if str(params.uri) != INBOX_URI:
            return types.ErrorData(code=types.INVALID_PARAMS, message=f"unknown resource {params.uri}")
        await resolve()
        try:
            text = await anyio.to_thread.run_sync(core.inbox_text)
        except Exception as error:
            return types.ErrorData(code=types.INTERNAL_ERROR, message=_one_line(error))
        return types.ReadResourceResult(contents=[
            types.TextResourceContents(uri=INBOX_URI, mime_type="text/plain", text=text)])

    # -- optional: the skill (MCP Skills extension) ----------------------------------

    def skill_result(ctx, body: dict) -> dict:
        """The 2026-07-28 caching fields on a modern connection; the bare body on a handshake one."""
        if getattr(ctx, "protocol_version", None) in link.modern_versions_all:
            return {"resultType": "complete", **body, "ttlMs": SKILL_TTL_MS, "cacheScope": "public"}
        return body

    async def list_skills(ctx, params):
        remember(ctx)
        return skill_result(ctx, {"skills": [published.entry]})

    async def get_skill(ctx, params):
        remember(ctx)
        if params.uri != SKILL_URI:
            return types.ErrorData(code=types.INVALID_PARAMS, message=f"no skill {params.uri}")
        return skill_result(ctx, {"skill": published.entry})

    def publish_skill(server) -> None:
        """Register the skill methods and declare the extension. Raises when an SDK part is missing;
        every fallible step runs before the first change to `server`."""
        from pydantic import BaseModel

        text, entry = load_skill()
        if not isinstance(getattr(server, "extensions", None), dict):
            raise AttributeError("Server.extensions is not available")
        add_request = server.add_request_handler
        list_params = types.PaginatedRequestParams

        class GetSkillParams(types.RequestParams):
            uri: str

        assert issubclass(GetSkillParams, BaseModel)
        add_request("skills/list", list_params, list_skills)
        add_request("skills/get", GetSkillParams, get_skill)
        server.extensions[SKILLS_EXTENSION] = {}
        published.text, published.entry = text, entry

    def make_server(instructions: str | None):
        def build():
            return Server("tackdown", instructions=instructions,
                          on_list_tools=list_tools, on_call_tool=call_tool,
                          on_list_resources=list_resources, on_read_resource=read_resource)

        server = build()
        if link.skill:
            try:
                publish_skill(server)
            except Exception as error:
                _skill_off(error)
                link.skill = False
                published.text = published.entry = None
                server = build()                   # all or nothing: no skill handler stays registered
        return server

    # -- optional: notifications ------------------------------------------------

    async def subscribe(ctx, params):
        remember(ctx)
        link.subscribed.add(str(params.uri))
        return types.EmptyResult()

    async def unsubscribe(ctx, params):
        link.subscribed.discard(str(params.uri))
        return types.EmptyResult()

    async def fetch_roots(session) -> None:
        link.roots_generation += 1
        generation = link.roots_generation
        done = anyio.Event()
        link.roots_pending = done
        try:
            roots = await _list_roots(sdk, session, core.report)
            if roots is not None and generation == link.roots_generation:   # the newest request wins
                link.roots = roots
        finally:
            done.set()

    def setup(server, group) -> None:
        """Register everything notifications need on `server`. Raises when an SDK part is missing;
        the caller then drops this server and builds a plain one, so nothing stays half-registered."""
        add_request = server.add_request_handler
        add_notification = server.add_notification_handler
        get_capabilities = server.get_capabilities
        subscriptions = sdk.subscriptions
        modern_versions = list(sdk.versions.MODERN_PROTOCOL_VERSIONS)
        bus = subscriptions.InMemorySubscriptionBus()
        listen = subscriptions.ListenHandler(bus)
        updated_event = subscriptions.ResourceUpdated(INBOX_URI)
        experimental = {CHANNEL_CAPABILITY: {}} if channel else None
        sdk_discover = server.get_request_handler("server/discover").handler
        # Probe the capabilities call with the arguments discover() uses, so an SDK that changed it
        # fails here and keeps its own discover handler.
        get_capabilities(experimental_capabilities=experimental, protocol_version=modern_versions[-1])

        async def initialized(ctx, params) -> None:
            remember(ctx)
            group.start_soon(identify)
            if not core.board_found:
                group.start_soon(fetch_roots, ctx.session)

        async def roots_changed(ctx, params) -> None:
            remember(ctx)
            if not core.board_found:
                group.start_soon(fetch_roots, ctx.session)

        async def discover(ctx, params):
            remember(ctx)
            try:
                result = types.DiscoverResult(
                    supported_versions=modern_versions,
                    capabilities=get_capabilities(experimental_capabilities=experimental,
                                                  protocol_version=ctx.protocol_version),
                    instructions=server.instructions)
            except Exception as error:
                core.report("server/discover", error)
                link.modern_channel = False        # not declared, so not sent on this protocol
                return await sdk_discover(ctx, params)
            link.modern_channel = channel
            return result

        add_request("resources/subscribe", types.SubscribeRequestParams, subscribe)
        add_request("resources/unsubscribe", types.UnsubscribeRequestParams, unsubscribe)
        async def listen_and_remember(ctx, params):
            remember(ctx)
            return await listen(ctx, params)

        add_request("subscriptions/listen", types.SubscriptionsListenRequestParams, listen_and_remember)
        add_request("server/discover", types.RequestParams, discover)
        add_notification("notifications/initialized", types.NotificationParams, initialized)
        add_notification("notifications/roots/list_changed", types.NotificationParams, roots_changed)
        link.bus, link.updated_event, link.modern_versions = bus, updated_event, modern_versions
        link.modern_channel = channel

    async def announce(announcement: Announcement) -> None:
        try:
            await link.bus.publish(link.updated_event)        # 2026-07-28: subscriptions/listen streams
        except Exception as error:
            core.report("resource update", error)
        session = link.session
        if session is None:
            return
        if INBOX_URI in link.subscribed:                      # handshake era: resources/subscribe
            try:
                await session.send_resource_updated(INBOX_URI)
            except Exception as error:
                core.report("resource update", error)
        modern = getattr(session, "protocol_version", None) in link.modern_versions
        if channel and (link.modern_channel or not modern):
            try:
                await session.send_notification(ChannelNotification(params=announcement.channel_params))
            except Exception as error:
                core.report("channel notification", error)

    async def watch() -> None:
        while True:
            await anyio.sleep(interval)
            announcement = await anyio.to_thread.run_sync(core.check)
            if announcement is not None:
                await announce(announcement)

    async with anyio.create_task_group() as group:
        link.group = group
        server = make_server(CHANNEL_INSTRUCTIONS if channel else None)
        try:
            setup(server, group)
            notifications = True
        except Exception as error:
            _notifications_off(error)
            notifications = False
            server = make_server(None)             # all or nothing: no optional handler stays registered
        options = server.create_initialization_options(
            experimental_capabilities={CHANNEL_CAPABILITY: {}} if channel and notifications else None)
        if notifications:
            group.start_soon(watch)
        await server.run(read_stream, write_stream, options)
        group.cancel_scope.cancel()


def serve(board_dir: Path | None, actor: str | None, sdk: SimpleNamespace | None = None, *,
          places: Sequence[str] = (), channel: bool = False, skill: bool = True,
          on_resolved: Callable[[Path], None] | None = None, interval: float = CHECK_SECONDS) -> None:
    """Serve MCP on stdio. With `board_dir` None the board is resolved on the first tool call; with
    `actor` None the identity is the client's name, decided after initialisation."""
    core = McpCore(actor, board_dir, places, on_resolved=on_resolved)
    sdk = sdk or load_sdk()

    async def run() -> None:
        async with sdk.stdio_server() as (read_stream, write_stream):
            await run_session(core, sdk, read_stream, write_stream, channel=channel, interval=interval,
                              skill=skill)

    sdk.anyio.run(run)
