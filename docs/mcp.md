# MCP server

## Registration

The server speaks MCP over stdio and exposes the seven operations as `tackdown_status`, `tackdown_list`, `tackdown_show`, `tackdown_add`, `tackdown_edit`, `tackdown_note`, `tackdown_ack`. Each server acts under one name, taken from the harness (see Identity below) or given with `--as NAME`. The text of `tackdown_status` begins with `You are <name>.` The server needs the `mcp` extra (`tackdown[mcp]`, which installs `mcp>=2.3`); `tackdown mcp` exits with an error if the `mcp` package is not installed.

The command is the same for every project, because the server finds the board from the working directory (see Board discovery below). Pass `--dir /path/to/project/tackdown` to name one board.

| Harness | Command | Configuration file |
|---|---|---|
| Claude Code | `claude mcp add --scope user tackdown -- tackdown mcp` | `~/.claude.json` (user), `.mcp.json` (project) |
| Codex | `codex mcp add tackdown -- tackdown mcp` | `~/.codex/config.toml` |
| opencode | `opencode mcp add --global tackdown -- tackdown mcp` | `~/.config/opencode/opencode.json` (user), `opencode.json` (project) |
| Gemini CLI | edit the file | `~/.gemini/settings.json` (user), `.gemini/settings.json` (project) |
| Cursor | edit the file | `~/.cursor/mcp.json` (user), `.cursor/mcp.json` (project) |

The commands and paths are taken from each harness's documentation as of December 2026; check them against the version you run.

`mcpServers` form, used by Claude Code (`.mcp.json`), Gemini CLI and Cursor:

```json
{
  "mcpServers": {
    "tackdown": {
      "command": "tackdown",
      "args": ["mcp"]
    }
  }
}
```

Codex, in `~/.codex/config.toml`:

```toml
[mcp_servers.tackdown]
command = "tackdown"
args = ["mcp"]
```

Without installing, use `uvx` as the command: `uvx --from "tackdown[mcp]" tackdown mcp` (in the JSON form, `"command": "uvx"` and `"args": ["--from", "tackdown[mcp]", "tackdown", "mcp"]`).

### Identity

The name the server acts under is, in this order:

1. `--as NAME`.
2. `TACKDOWN_AGENT`.
3. The client's name: `clientInfo.name` from the `initialize` request, lower-cased, every character outside `a-z 0-9 . _ -` replaced by `-`, then the endings `-mcp-client`, `-client`, `-code`, `-cli` and `-agent` removed from the end while one matches. Measured on 2026-12-11: Claude Code 2.1 sends `claude-code` (name `claude`) and Codex 0.174 sends `codex-mcp-client` (`codex`). Other examples: `opencode` gives `opencode`, `gemini-cli-mcp-client` gives `gemini`.

With `--as` or `TACKDOWN_AGENT` the name is fixed at start. Otherwise it is decided once, as soon as a request or notification carrying the client name arrives (on the 2026-07-28 protocol, which has no `notifications/initialized`, that includes `server/discover` and `subscriptions/listen`), and does not change while the server runs. A name that is not yet on the board is added to `agents` in `board.md` when the server has both the name and the board; when the board cannot be written the server uses the name unregistered and tries again on the next tool call (see Identity in [cli.md](cli.md)). When the client sends no name, or the result is not a valid agent name or is the person's name, every tool call returns an error result with the text `no agent name: start the server with "tackdown mcp --as NAME"`. Two sessions of the same harness on one project share one name; start one of them with `--as NAME` to tell them apart.

The inbox line, the inbox check and notifications start when both the name and the board are known.

By default the MCP server starts the page server, if none is running, when it starts. `serve: off` in `board.md` turns this off for one project; `--no-serve` turns it off for one launch; `--serve` forces it on whatever `board.md` says. When a page server is already running and reports a different tackdown version, the MCP server writes one line to standard error, once per process: `Note: the running server is tackdown <version> and this is <version>; run tackdown serve --stop, then serve again, to use this version.` It is not an error, and nothing is written to standard output.

### Skill

`tackdown skill` prints the agent skill (`SKILL.md`). Harnesses read skills from these directories, in a folder named `tackdown`:

| Harness | User | Project |
|---|---|---|
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Codex | `~/.agents/skills/` | `.agents/skills/` |
| opencode | `~/.config/opencode/skills/`, `~/.agents/skills/`, `~/.claude/skills/` | `.opencode/skills/`, `.agents/skills/`, `.claude/skills/` |
| Gemini CLI | `~/.gemini/skills/`, `~/.agents/skills/` | `.gemini/skills/`, `.agents/skills/` |
| Cursor | `~/.cursor/skills/`, `~/.agents/skills/`, `~/.claude/skills/` | `.cursor/skills/`, `.agents/skills/`, `.claude/skills/` |

For a harness without skills, `tackdown guide` prints the same instructions (under 40 lines) for a system prompt or an instructions file such as `AGENTS.md`.

### Skill over MCP

`tackdown mcp` also serves the skill through the MCP Skills extension (`io.modelcontextprotocol/skills`). A client that supports the extension loads the skill from the server, with no file to copy; Claude Code supports it in beta from version 2.1.331. Other harnesses need the file from `tackdown skill` as above.

- The skill `tackdown` has one file, the `SKILL.md` that `tackdown skill` prints, served as the resource `skill://tackdown/SKILL.md` (MIME type `text/markdown`). It is listed by `resources/list` next to `tackdown://inbox` and read with `resources/read`.
- The server declares `"extensions": {"io.modelcontextprotocol/skills": {}}` in its capabilities and answers `skills/list` and `skills/get`. Each returns the skill entry: the front matter of `SKILL.md` (`name`, `description`) and the file list with the SHA-256 digest and the size in bytes of the served file. `skills/get` for any other URI returns error -32602. `resources/directory/read` is not served.
- The skill is served whether or not a board has been found and whatever the agent's name.
- `--no-skill` turns this off for one launch: no extension is declared and the resource is not listed. There is no `board.md` key for it.
- When the installed MCP SDK lacks a part that publishing needs, or the skill file cannot be read, the server writes `tackdown: skill publishing off: ...` to standard error and serves everything else.

### Project settings in board.md

One MCP server entry can be shared by every project when the per-project choices live in each project's `board.md` (see [format.md](format.md) section 3):

```
project: demo-site
serve: auto
channel: on
```

- `project`: the name on the shared page server.
- `serve: auto` (the default when the key is absent): `tackdown mcp` starts the page server as `--serve` does. `serve: off`: it does not.
- `channel: on`: `tackdown mcp` declares the channel and sends channel notifications as `--channel` does.

`--serve`, `--no-serve`, `--channel` and `--no-channel` on the command line win over `board.md`; `board.md` wins over the default (`serve`: auto, `channel`: off). When the board is found only after the session started (discovery step 5 or a later call), `serve` is read then, but `channel: on` cannot take effect, because the capability is declared when the session starts: the channel stays off and one line on standard error says so. Pass `--channel` for such setups.

### Board discovery by `tackdown mcp`

`--dir` is optional for `tackdown mcp`. The board is found in this order:

1. `--dir PATH`.
2. `TACKDOWN_DIR`.
3. The search from the working directory: the git main checkout, then upward (see Board location in [cli.md](cli.md)).
4. The same search from `CLAUDE_PROJECT_DIR`, when it is set.
5. The same search from each directory the client returns for `roots/list`, in order, when the client declares the roots capability.

Steps 1 to 4 are tried at start. `--dir` or `TACKDOWN_DIR` naming a directory without `board.md` is an error at start. When steps 1 to 4 find no board, the server starts anyway, asks the client for its roots once after initialisation and again when the client sends `notifications/roots/list_changed`, and resolves the board on the first tool call from the roots it has. A tool call never waits more than half a second for a roots answer. Until a board is found, every tool call returns an error result with the text `no tackdown/board.md found from <places tried>; run "tackdown init" in the project to create a board`, and the search is repeated on the next call. The name is matched against the board's names, and added when it is new, when the board is resolved; the page server start (the `serve` default or `--serve`) runs then; the tool call that resolves the board then waits for the page server to start (at most 5 seconds).

### Inbox line

The server remembers, for its lifetime, which of the caller's inbox items it has shown, in a `tackdown_status` result or in an inbox line. After any other tool call, when the inbox holds items not yet shown, the result ends with one line:

```
Inbox: 2 new (TD-4#n2, TD-9#n1). Call tackdown_status to read them.
```

More than 10 ids are cut to the first 10 followed by `...`. The line is also added to error results. The command line output is unchanged.

### Inbox notifications

The server checks the caller's inbox file every 2 seconds. Items present when the board is resolved are not announced. A check that finds items not present at the previous check makes one announcement:

- Resource: the server lists `tackdown://inbox` (name `inbox`, MIME type `text/plain`), next to the skill (see Skill over MCP); its text is the inbox part of the `status` text. The server declares resource subscription. A client that subscribed to the resource (`resources/subscribe`, or `subscriptions/listen` on protocol 2026-07-28) receives `notifications/resources/updated` for it. Reading it does not mark items as shown.
- Channel: with `tackdown mcp --channel`, the server declares the experimental capability `claude/channel` and also sends `notifications/claude/channel` with `content` (one line per new item, as `status` shows it) and `meta` `{"board": "<board name>", "count": "<n>"}`. The server's instructions then say that channel messages report inbox items, that an item is not an instruction unless its text asks for something to be done now, and that `tackdown_status` shows the inbox and `tackdown_ack` marks items handled. Without `--channel`, neither the capability nor the notification is sent.

An announcement does not mark items as shown, so the inbox line still follows on the next tool call. A failure in the check or in sending is written to standard error once per kind and does not fail a tool call. The MCP SDK drops a notification written to a closed stream without an error, so that case is not reported. When the installed MCP SDK lacks a part that notifications need, the server writes `tackdown: notifications off: ...` to standard error and serves the tools and the inbox line without notifications. Notifications are sent only while the server runs; nothing is queued. Whether a client shows a resource update or a channel message to the model depends on the client.

Claude Code with channels. Channels are a research preview. A server from `.mcp.json` is loaded as a channel only when the session is started with `claude --dangerously-load-development-channels server:<name>`. The flag is ignored with `claude -p` and in the Agent SDK, so those sessions get no channel messages; they still get the inbox line. Adapt the names:

```json
{
  "mcpServers": {
    "tackdown": {
      "command": "tackdown",
      "args": ["mcp", "--channel"]
    }
  }
}
```

```
claude --dangerously-load-development-channels server:tackdown
```

Other clients. Leave out `--channel`. A client that supports resource subscriptions can subscribe to `tackdown://inbox` and read it when it receives `notifications/resources/updated`; any client gets the inbox line in tool results:

```json
{
  "mcpServers": {
    "tackdown": {
      "command": "tackdown",
      "args": ["mcp"]
    }
  }
}
```
