"""Command line: the seven agent operations generated from OPS, plus board management."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import asdict
from importlib import resources
from pathlib import Path

from . import __version__
from .board import Board
from .errors import BadRequest, BoardError, TackdownError
from .ops import OPS, run_op
from .store import find_board_dir, init_board


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise BadRequest(message)


def _add_globals(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dir", dest="g_dir", metavar="PATH", default=argparse.SUPPRESS,
                        help="Board directory. Default: TACKDOWN_DIR, then search upward.")
    parser.add_argument("--as", dest="g_as", metavar="NAME", default=argparse.SUPPRESS,
                        help="Your name. Default: TACKDOWN_AGENT.")
    parser.add_argument("--json", dest="g_json", action="store_true", default=argparse.SUPPRESS,
                        help="Print the result as one JSON document.")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="tackdown", description="Local Markdown-file task tracker.")
    _add_globals(parser)
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name: str, help: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help, description=help)
        _add_globals(p)
        return p

    for op in OPS:
        p = command(op.name, op.help)
        for param in op.params:
            if param.positional:
                p.add_argument(param.name, metavar=param.name.upper(), help=param.help)
            else:
                suffix = f" Values: {', '.join(param.choices)}." if param.choices else ""
                p.add_argument(f"--{param.name}", dest=param.name, metavar="VALUE", help=param.help + suffix)
                if param.name == "assignee":                 # the name before design 21; not shown in help
                    p.add_argument("--owner", dest="assignee", metavar="VALUE", help=argparse.SUPPRESS)
        if op.name == "status":
            p.add_argument("--wait", type=float, metavar="SECONDS",
                           help="Wait up to this many seconds for an inbox item first.")

    p = command("init", "Create a board.")
    p.add_argument("--name", help="Board name. Default: the name of the directory that holds the board.")
    p.add_argument("--prefix", help="Card id prefix, like TD. Default: derived from the name.")
    p.add_argument("--agents", default="", help="Comma-separated agent names. Default: none; "
                                                "an agent is added when it first acts.")
    p.add_argument("--default-agent", help="Agent that receives what the person writes on a card with no "
                                           "assignee when nobody else is addressed. Default: not set; the first "
                                           "agent is then used.")
    p.add_argument("--default-owner", dest="default_agent", help=argparse.SUPPRESS)   # the name before design 21
    p.add_argument("--human", default="user", help="Name of the person. Default: user.")
    command("check", "Validate every board file and reference.")
    p = command("watch", "Print one line for each new item in your inbox until stopped. Needs --as.")
    p.add_argument("--all", dest="show_all", action="store_true",
                   help="Print the items already in the inbox first.")
    command("guide", "Print the agent instructions.")
    command("skill", "Print the agent skill file (SKILL.md).")
    p = command("milestone", "Add or edit milestones.")
    msub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    for action in ("add", "edit"):
        mp = msub.add_parser(action, help=f"{action.capitalize()} a milestone.")
        _add_globals(mp)
        mp.add_argument("milestone_id", metavar="ID", help="Milestone id, like M1.")
        if action == "add":
            mp.add_argument("title", metavar="TITLE", help="Milestone title.")
        else:
            mp.add_argument("--title", help="New title.")
        mp.add_argument("--body", help="Milestone description.")
        mp.add_argument("--state", help="Milestone state: planned, active, released.")
        mp.add_argument("--order", help="Sort order, a whole number.")
    p = command("serve", "Serve the web page of every registered project from one server per user.")
    p.add_argument("--port", type=int, help="Port, used only when this command starts the server. Default: 8737.")
    p.add_argument("--host", help="Host, used only when this command starts the server. Default: 127.0.0.1.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--detach", action="store_true",
                      help="Start the server in the background when none is running, then return.")
    mode.add_argument("--stop", action="store_true", help="Stop the running server.")
    mode.add_argument("--status", action="store_true", help="Show the server and the registered projects.")
    mode.add_argument("--unregister", action="store_true", help="Remove this project from the registry.")
    mode.add_argument("--solo", action="store_true",
                      help="Serve only this board in the foreground, without the registry. Needs --port.")
    mode.add_argument("--run-server", action="store_true", help=argparse.SUPPRESS)
    p = command("mcp", "Run the MCP server on stdio. Identity: --as, else TACKDOWN_AGENT, "
                       "else the MCP client's name.")
    serve_opts = p.add_mutually_exclusive_group()
    serve_opts.add_argument("--serve", dest="serve", action="store_const", const=True, default=None,
                            help="Make sure the page server is running, as serve --detach does. "
                                 "Default: serve in board.md (auto).")
    serve_opts.add_argument("--no-serve", dest="serve", action="store_const", const=False,
                            help="Do not start the page server, whatever board.md says.")
    channel_opts = p.add_mutually_exclusive_group()
    channel_opts.add_argument("--channel", dest="channel", action="store_const", const=True, default=None,
                              help="Also announce new inbox items as claude/channel notifications. "
                                   "Default: channel in board.md (off).")
    channel_opts.add_argument("--no-channel", dest="channel", action="store_const", const=False,
                              help="No claude/channel notifications, whatever board.md says.")
    p.add_argument("--no-skill", dest="skill", action="store_false",
                   help="Do not publish the tackdown skill through the MCP Skills extension.")
    return parser


def _emit(args: argparse.Namespace, data: object, text: str) -> None:
    print(json.dumps(data, indent=2) if getattr(args, "g_json", False) else text)


def _int(name: str, value: str) -> int:
    try:
        return int(value.strip())
    except ValueError:
        raise BadRequest(f"invalid {name} {value!r}: use a whole number") from None


def _actor(args: argparse.Namespace) -> str | None:
    return getattr(args, "g_as", None) or os.environ.get("TACKDOWN_AGENT") or None


def _require_actor(args: argparse.Namespace, what: str) -> str:
    actor = _actor(args)
    if actor is None:
        raise BadRequest(f"{what} needs an identity: pass --as NAME")
    return actor


def _init(args: argparse.Namespace) -> int:
    root = Path(getattr(args, "g_dir", None) or "tackdown")
    agents = [a.strip() for a in args.agents.split(",") if a.strip()]
    store = init_board(root, name=args.name, prefix=args.prefix, human=args.human,
                       agents=agents, default_agent=args.default_agent)
    path = str(root.resolve())
    text = (f"Created board at {path}\n"
            f"Next: tackdown --as {store.read_config().effective_default_agent or 'NAME'} add \"First task\"\n"
            f"Then: tackdown serve")
    _emit(args, {"path": path}, text)
    return 0


def _check(args: argparse.Namespace) -> int:
    problems = Board(find_board_dir(getattr(args, "g_dir", None))).check()
    text = "\n".join(f"{p.level}: {p.path}: {p.message}" for p in problems) or "No problems found."
    _emit(args, [asdict(p) for p in problems], text)
    return 1 if any(p.level == "error" for p in problems) else 0


def _watch(args: argparse.Namespace) -> int:
    from .watch import watch

    actor = _require_actor(args, "watch")
    board = Board(find_board_dir(getattr(args, "g_dir", None)))
    return watch(board, actor, show_all=args.show_all, as_json=getattr(args, "g_json", False))


def _guide(args: argparse.Namespace) -> int:
    text = resources.files("tackdown").joinpath("guide.md").read_text(encoding="utf-8")
    try:
        human = Board(find_board_dir(getattr(args, "g_dir", None))).store.read_config().human
    except BoardError:
        human = "user"
    print(text.replace("{human}", human), end="")
    return 0


def _skill(args: argparse.Namespace) -> int:
    """Print SKILL.md: the packaged copy, else the repository file of a source checkout."""
    from .skill import skill_bytes

    try:
        data = skill_bytes()
    except OSError:
        print("error: the skill file is not available", file=sys.stderr)
        return 1
    sys.stdout.flush()
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    return 0


def _milestone(args: argparse.Namespace) -> int:
    board = Board(find_board_dir(getattr(args, "g_dir", None)))
    order = _int("order", args.order) if args.order is not None else None
    if args.action == "add":
        result = board.milestone_add(args.milestone_id, args.title, order=order, body=args.body or "",
                                     **({"state": args.state} if args.state else {}))
        verb = "Added"
    else:
        result = board.milestone_edit(args.milestone_id, title=args.title, state=args.state, order=order,
                                      body=args.body)
        verb = "Updated"
    milestone = result.milestone
    lines = [f"{verb} milestone {milestone.id}: {milestone.title} ({milestone.state}, order {milestone.order})"]
    lines.extend(f"Warning: {w}" for w in result.warnings)
    _emit(args, {**asdict(milestone), "warnings": result.warnings}, "\n".join(lines))
    return 0


def _project_rows(entry: dict | None, projects) -> list[dict]:
    from .checkouts import branch_label
    from .registry import project_url

    return [{"name": p.name, "dir": str(p.dir), "url": project_url(entry, p.name) if entry else None,
             "branch": branch_label(p.dir)} for p in projects]


def _serve_result(args: argparse.Namespace, url: str | None, started: bool, rows: list[dict],
                  text: str, **extra) -> int:
    _emit(args, {"url": url, "started": started, "projects": rows, **extra}, text)
    return 0


def _serve(args: argparse.Namespace) -> int:
    from . import registry as registries
    from . import server

    reg = registries.Registry()
    host = args.host or registries.DEFAULT_HOST
    port = args.port if args.port is not None else registries.DEFAULT_PORT
    if args.run_server:
        server.run_shared(reg, host, port)
        return 0
    if args.stop:
        entry = registries.stop_server(reg, host=host, port=port)
        url = registries.base_url(entry) if entry else None
        text = f"Stopped the server at {url}" if entry else "No server is running."
        return _serve_result(args, url, False, _project_rows(None, reg.projects()), text, stopped=bool(entry))
    if args.status:
        entry = registries.find_server(reg, host, port)
        info = registries.server_info(entry)
        entry = entry if info else None
        version = info["tackdown"] if info else None
        rows = _project_rows(entry, reg.projects())
        lines = [f"Server: {registries.base_url(entry)} (pid {entry['pid']}, tackdown {version})"
                 if entry else "No server is running."]
        lines.append("Projects:" if rows else "No projects are registered.")
        lines += [f"  {r['name']}  {r['url'] or '-'}  {r['dir']}" + (f"  branch {r['branch']}" if r["branch"] else "")
                  for r in rows]
        return _serve_result(args, registries.base_url(entry) if entry else None, False, rows,
                             "\n".join(lines), version=version)
    board_dir = find_board_dir(getattr(args, "g_dir", None))
    if args.solo:
        if args.port is None:
            raise BadRequest("--solo needs --port")
        server.run_solo(board_dir, host, port)
        return 0
    if args.unregister:
        removed = reg.unregister(board_dir)
        entry = registries.live_server(reg)
        text = f"Removed {removed.name} from the registry." if removed else "This project is not registered."
        return _serve_result(args, None, False, _project_rows(entry, reg.projects()), text,
                             removed=removed.name if removed else None)
    project = reg.register(board_dir)
    entry = registries.find_server(reg, host, port)
    info = registries.server_info(entry)
    entry = entry if info else None
    started = False
    if entry is None and args.detach:
        entry = registries.start_detached(reg, host, port)
        started = True
    if entry is None:
        server.run_shared(reg, host, port, project)
        return 0
    url = registries.project_url(entry, project.name)
    lines = [f"Started the server: {url}" if started else f"Server running: {url}"]
    notes = []
    if not started and args.port is not None and args.port != entry["port"]:
        notes.append(f"Note: a server is already running on port {entry['port']}; "
                     f"--port and --host were not used.")
    if not started and info["tackdown"] != __version__:
        notes.append(_version_note(info["tackdown"]))
    for note in notes:
        if getattr(args, "g_json", False):
            print(note, file=sys.stderr)
        else:
            lines.append(note)
    return _serve_result(args, url, started, _project_rows(entry, reg.projects()), "\n".join(lines))


def _version_note(running: str) -> str:
    return (f"Note: the running server is tackdown {running} and this is {__version__}; "
            f"run tackdown serve --stop, then serve again, to use this version.")


_version_noted = False      # the version note of `mcp` is written once per process


def _start_page_server(board_dir: Path) -> None:
    """For `mcp --serve`: what `serve --detach` does. A failure is one line on standard error. A running
    server of another tackdown version gives the note `serve` prints, once, on standard error."""
    global _version_noted
    from . import registry as registries

    try:
        _, entry, started = registries.ensure_server(registries.Registry(), board_dir, registries.DEFAULT_HOST,
                                                     registries.DEFAULT_PORT)
    except Exception as error:
        message = " ".join(str(error).split()) or type(error).__name__
        print(f"tackdown: page server not started: {message}", file=sys.stderr, flush=True)
        return
    if started or _version_noted:
        return
    try:
        running = (registries.server_info(entry) or {}).get("tackdown")
    except Exception:
        return
    if running and running != __version__:
        _version_noted = True
        print(_version_note(running), file=sys.stderr, flush=True)


def _mcp(args: argparse.Namespace) -> int:
    actor = _actor(args)
    from . import mcp_server

    board_dir, places = mcp_server.start_search(getattr(args, "g_dir", None), os.environ, Path.cwd())

    try:
        sdk = mcp_server.load_sdk()
    except ImportError as error:
        if (error.name or "").split(".")[0] not in mcp_server.SDK_MODULES:
            raise
        print('error: MCP support is not installed. Install with: pip install "tackdown[mcp]"', file=sys.stderr)
        return 1
    config = Board(board_dir).store.read_config() if board_dir is not None else None
    serve, channel = mcp_server.launch_settings(args.serve, args.channel, config)
    on_resolved = None
    if board_dir is not None:
        if serve:
            _start_page_server(board_dir)
    else:
        def on_resolved(found: Path) -> None:
            """board.md settings of a board found after the MCP session started (design 18.2)."""
            late_serve, late_channel = mcp_server.launch_settings(
                args.serve, args.channel, Board(found).store.read_config())
            if late_serve:
                _start_page_server(found)
            if late_channel and not channel:
                print(mcp_server.LATE_CHANNEL_TEXT, file=sys.stderr, flush=True)
    mcp_server.serve(board_dir, actor, sdk, places=places, channel=channel, on_resolved=on_resolved,
                     skill=args.skill)
    return 0


def _operation(args: argparse.Namespace) -> int:
    board = Board(find_board_dir(getattr(args, "g_dir", None)))
    actor = _actor(args)
    if args.command == "status" and args.wait is not None:
        board.wait_for_inbox(_require_actor(args, "status --wait"), args.wait)
    names = {p.name for op in OPS if op.name == args.command for p in op.params}
    given = {name: getattr(args, name) for name in names if getattr(args, name, None) is not None}
    data, text = run_op(board, args.command, given, actor)
    _emit(args, data, text)
    return 0


_COMMANDS = {"init": _init, "check": _check, "watch": _watch, "guide": _guide, "skill": _skill, "milestone": _milestone,
             "serve": _serve, "mcp": _mcp}


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        return _COMMANDS.get(args.command, _operation)(args)
    except SystemExit as exit:
        return exit.code if isinstance(exit.code, int) else 1
    except TackdownError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.exit_code
    except OSError as error:
        where = f": {error.filename}" if error.filename else ""
        print(f"error: {' '.join(str(error.strerror or error).split())}{where}", file=sys.stderr)
        return 1
