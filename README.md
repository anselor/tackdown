# tackdown

tackdown is a local task and progress tracker shared by a person and one or more AI agents working in a project repository.

- Board state is Markdown files with front matter, stored in the repository. Git records history as readable diffs.
- Agents read and change the board through seven operations, as shell commands or as MCP tools.
- A localhost web page shows a kanban board, a roadmap and an inbox. The person queues a limited set of actions and submits them as one batch.
- The core uses only the Python standard library. MCP support is an optional extra.

tackdown is not:

- a replacement for GitHub or GitLab issues, and it does not sync with them;
- a hosted service: there is no authentication and no accounts, and the web page binds to localhost by default;
- a merge tool: boards that diverged on different branches are not merged;
- a time tracker: there are no estimates, sprints, custom fields or custom states.

The `tackboard` package on PyPI is a different, unrelated project.

## Install

The package is not published. Install from a local path or a git checkout. Python 3.11 or newer. Tested on Linux; Windows and macOS are untested.

```
uv tool install /path/to/tackdown
```

Run once without installing:

```
uvx --from /path/to/tackdown tackdown --help
```

The MCP server needs the `mcp` extra, which requires `mcp>=2.3`:

```
uv tool install "/path/to/tackdown[mcp]"
uvx --from "/path/to/tackdown[mcp]" tackdown mcp --as claude
```

## Quick start

```
$ tackdown init --name "Demo" --prefix TD --agents claude,alpha,beta --default-owner claude
Created board at /path/to/project/tackdown
Next: tackdown --as claude add "First task"
Then: tackdown serve

$ tackdown milestone add M1 "M1: first release" --state active --order 20
Added milestone M1: M1: first release (active, order 20)

$ tackdown --as claude add "Validate the config file on load" --type bug --priority high --milestone M1
Created TD-1
TD-1 type=bug state=todo priority=high milestone=M1 | Validate the config file on load

$ tackdown --as claude status
Cards: todo 1
Milestone M1 (active) 0% of 1: todo 1
Inbox (0): nothing to handle.

$ tackdown serve --detach
Started the server: http://127.0.0.1:8737/p/project/
```

`init` creates `./tackdown/` unless `--dir PATH` is given. `--human NAME` sets the person's name; the default is `user`. `serve` is described under Page server below. Output of every operation is compact plain text; `--json` prints the same data as JSON; `docs/api.md` lists the keys.

## Operations

The command line and the MCP tools are generated from one table. Names and arguments are the same on both. In a shell, `id`, `title`, `text` and `items` are positional and every other argument is `--name VALUE`. As MCP tools the names are prefixed `tackdown_` and every argument is a string.

| Operation | Purpose | Arguments |
|---|---|---|
| `status` | Show the board summary and your inbox. Start here. | none (shell only: `--wait SECONDS`) |
| `list` | List cards, one line each. Done cards and epics are hidden unless you filter for them. | `state`, `type`, `owner`, `milestone`, `parent`, `label`, `mine`, `offset`, `count` |
| `show` | Show one card with its notes. | `id` (required), `all` |
| `add` | Create a card. Returns the new card id. | `title` (required), `type`, `body`, `milestone`, `parent`, `priority`, `owner`, `prefix`, `links` |
| `edit` | Change fields of a card. Moving a card to blocked needs a note saying what it waits on. | `id` (required), `state`, `title`, `priority`, `owner`, `milestone`, `parent`, `labels`, `links`, `next`, `body`, `note` |
| `note` | Add a note to a card. To answer a question use kind=answer and to=<note id>. | `id` (required), `text` (required), `kind`, `to` |
| `ack` | Mark inbox items as handled. | `items` (required) |

Fixed values:

- `type`: `epic`, `feature`, `bug`, `task`.
- `state`: `todo`, `active`, `blocked`, `verify`, `done`.
- `priority`: `low`, `normal`, `high`, `urgent`.
- `kind`: `note`, `question`, `answer`.
- `mine`, `all`: `yes` or `no` (`true` and `false` are also accepted).
- `list` returns 30 cards by default; the last line gives the total and the `offset` for the next page.
- `show` returns the last 10 notes unless `all` is `yes`.
- `edit` accepts `none` to clear `owner`, `milestone`, `parent`, `labels`, `links` and `next`. An empty argument means not given.
- `labels`, `links` and `items` are comma-separated.
- `links`: paths relative to the repository root (the git top level that holds the board directory, or the board directory's parent outside git) and `http://` or `https://` URLs, for example `docs/export-plan.md,shots/report.png,https://example.org/spec`. A path may not be absolute, start with `~`, contain a `..` or `.` segment, or point inside `.git`; spaces, commas, quotes, brackets and backslashes are refused. A path that does not exist is accepted with a warning. `show` lists the links.

An error is one line: what was wrong, then the accepted values or the nearest ids. Exit code 2 is a bad request; exit code 1 is a board problem.

```
$ tackdown --as alpha edit TD-1 --state blocked
error: a blocked card needs a note: say what it is waiting on
$ tackdown list --state nope
error: invalid state 'nope': use one of todo, active, blocked, verify, done
```

Commands that are not operations: `init`, `serve`, `mcp`, `check`, `guide`, `milestone add`, `milestone edit`. `milestone add ID TITLE` and `milestone edit ID` take `--title` (edit only), `--state`, `--order` and `--body`.

`status` lists epics that have no milestone under `No milestone`. `list` and `status` report files they cannot read under `Problems`.

## Identity

Operations that write, and `ack`, need an identity. There is no default.

- Shell: `--as NAME` on the command, or `TACKDOWN_AGENT=NAME` in the environment.
- MCP: the server is started with `tackdown mcp --as NAME`. Tools take no identity argument.
- `status` and `list` run without an identity; `status` then omits the inbox.
- `NAME` must be the person's name or an agent listed in `board.md`.
- The person uses the same commands with `--as` set to the `human` name.

## Page server

One page server per user serves the page of every registered project. Each project's page is at `http://127.0.0.1:8737/p/<name>/`; `http://127.0.0.1:8737/` opens the only project, or lists the projects when there are several. The command line, the MCP tools and the Python API do not use the server; they read and write the board files directly. The server only serves the page and applies what the person submits from it.

| Command | Effect |
|---|---|
| `tackdown serve` | Registers this project. When a server is running, prints the project's URL and exits; otherwise runs the server in the foreground. |
| `tackdown serve --detach` | Registers this project. When no server is running, starts one as a background process and returns once it answers (at most 5 seconds). Prints the project's URL. |
| `tackdown serve --stop` | Stops the running server. Works outside a project. With `--port` (and `--host`), also finds a server on that address whose registry entry was lost. |
| `tackdown serve --status` | Prints the server URL and version, or that none is running, and the registered projects with their URLs, with the branch after each directory when it can be read. Works outside a project. |
| `tackdown serve --unregister` | Removes this project from the registry. |
| `tackdown serve --solo --port N` | Serves only this board in the foreground, with the same routes, without the registry. |
| `tackdown mcp --as NAME --serve` | Does what `serve --detach` does, then serves MCP. A failure is one line on standard error, and MCP starts anyway. `serve: auto` in `board.md` does the same without the option; `--no-serve` turns it off for one launch. |

- `--port` (default 8737) and `--host` (default 127.0.0.1) apply only when the command starts the server. When a server is already running on another port, its URL is printed with a note that the options were not used. When the running server reports a different tackdown version, a note suggests `tackdown serve --stop` and serving again. With `--json`, notes go to standard error.
- With `--json`, `--detach`, `--stop`, `--status`, `--unregister` and `serve` with a running server print one JSON object with `url`, `started` (whether this command started the server) and `projects` (each with `name`, `dir`, `url` and `branch`). `--stop` adds `stopped`; `--unregister` adds `removed`.
- The registry is `registry.json` in the per-user state directory: `$TACKDOWN_STATE_DIR` when set; otherwise `$XDG_STATE_HOME/tackdown` or `~/.local/state/tackdown` on Linux, `~/Library/Application Support/tackdown` on macOS, `%LOCALAPPDATA%\tackdown` on Windows. A detached server writes its output to `server.log` there. Nothing in a board directory refers to the registry. See docs/api.md 2.12 and 2.13.
- A project is named by `project` in its `board.md`, or else after the directory that holds its board directory, lower-cased; directories with the same name are checkouts of one project: the first is named `<name>`, a later one `<name>@<directory>` (for example `app@feature-x`; the parent directory's name when the directory is named like the project), and the page header then shows a select to switch between them, labelled with each directory and its branch. When `project` is added, changed or removed, the next registration of that directory (`serve`, `serve --detach`, `mcp --serve`) renames the entry; `serve --status` and the `/` list show the registered name. `serve --solo` uses `project` in its routes. A renamed project starts with no page settings of its own. A project whose board is gone is dropped.
- A detached server runs until `tackdown serve --stop` or the end of the session or machine. It never stops on its own.
- One registry and one server per user account. A second server on another port needs `--solo` or another `TACKDOWN_STATE_DIR`. Singleness relies on the port bind and holds only for one `--host` value: servers started at the same moment with different hosts (such as `127.0.0.1` and `::1`) can both run, and only the last one is recorded.
- The page keeps its settings per project. On the first visit to a project with no settings of its own, it copies the settings the first build stored without a project name.

## Web page and the person's queue

The page is one HTML file with inline CSS and JavaScript. It makes no external requests and refreshes when a board file changes. The header shows the project name; when the server serves more than one project, the name links to the project list. Filters, grouping and collapsed state are kept in the browser per project.

Views:

- Board: columns To do, Active, Blocked, Verify and Done; filters for milestone, epic, type, owner, label and text; a progress bar for the selected milestone. Epics are not shown as cards; the Epic filter shows the children of one epic, or the cards with no epic. A card shows its id, type, title, priority and owner, a "needs you" mark when it has an open question for the person, and a "pending" mark when it has queued actions. A card expands in place to show its summary and `Next`, and opens in an overlay with the full description, notes, links and the three actions. The Done column shows the 10 most recently updated cards with a Show all button, and can be collapsed to a thin strip; the collapsed state is kept in the browser. The board summary from `board.md` is shown above the board, collapsed until opened; the choice is kept in the browser.
- Views row, above the filters: one built-in chip per card type shown in columns (Features, Bugs, Tasks), then the saved views. One click applies a view, a click on another switches, and a click on the active chip clears the filters. Save view stores the current filters and grouping under a name; the pencil on a saved chip renames or deletes it. Each change starts from the list on the server, so a view changed elsewhere is not lost; renaming or deleting a view that was removed elsewhere says so. Changing a filter by hand deselects the chip. A name the server refuses is shown beside the row with the server's message.
- Group by: none, epic or milestone. Grouped, the board is a set of horizontal bands, one per epic or milestone in roadmap order and a last band for cards with no epic or milestone. Each band has the five columns, a header with its title, a progress bar and percentage, and a toggle that collapses it; an epic's title opens the epic. Column counts are per band; the Done rules apply per band and the Done collapse is one setting for all bands. Band and column headers stay visible while scrolling. With a filter set, bands with no matching card are hidden. The grouping and the collapsed bands are kept in the browser.
- Links, in the card overlay: images are shown inline and open full size in a new tab; Markdown and text files have a Show button that loads them in place (Markdown rendered by the page's renderer, other text as plain text; files over 200,000 bytes are offered as a link instead); other files and URLs are links that open in a new tab; a path that does not exist is marked missing. Relative links and images in card text point at the project's `/p/<name>/files/` from the repository root; in a shown Markdown file they are taken from that file's folder and may not leave the repository root. A relative target with a `.` or `..` segment in card text is not made a link. Images from other sites are never loaded.
- Roadmap: milestones in order, each with a bar segmented by card state, a percentage and a count, and its epics beneath with their own bars. Epics without a milestone are listed last under No milestone. Selecting a milestone or epic opens the board filtered to it.
- Inbox: questions for the person, other items for the person, and submitted items that agents have not acknowledged. Dismiss on the person's own items acknowledges them at once; it is not queued.

The person can queue three kinds of action against a card:

- set the priority;
- answer an open question;
- add a note, which may contain `@mentions`.

Queued actions are shown in the Pending panel, which is opened from the Pending button in the header; each action can be edited or deleted. Nothing on the board changes while actions are pending. Submit applies every action to the card files in one step. If any action no longer applies (for example a question was answered meanwhile), nothing is applied and the panel shows which action failed and why. A priority change to the value the card already has is skipped. Priority changes are recorded as `change` notes, answers and notes are appended, and an inbox item is written for anyone mentioned, for the author of an answered question, and for the card owner when the card is `active` (see Addressees in [docs/format.md](docs/format.md)). Agents see the changes the next time they run `status`. The page polls the server every 2 seconds, reloads data when a board file has changed, and shows "Disconnected, retrying" when the server cannot be reached. The queue is stored in `tackdown/.draft.json`.

Saved views (a name and a set of board filters) are stored in `tackdown/views.json` and written by the page through `PUT /api/views`; agents and operations do not use them. The format is in [docs/format.md](docs/format.md).

The server sends a file under the repository root at `/p/<name>/files/<path>`, read-only, only when the path is in some card's `links` or is the target of a relative Markdown link in a card's description, `Next` or notes. The file must resolve (symlinks followed) inside the repository root, not inside `.git`, and be at most 20,000,000 bytes. Everything else is 404. Responses carry `X-Content-Type-Options: nosniff` and `Content-Security-Policy: sandbox`. There is no upload and no editing.

## MCP registration

The server speaks MCP over stdio and exposes the seven operations as `tackdown_status`, `tackdown_list`, `tackdown_show`, `tackdown_add`, `tackdown_edit`, `tackdown_note`, `tackdown_ack`. Start one server per agent identity.

Claude Code. `claude mcp add --help` documents the form `claude mcp add [options] <name> <commandOrUrl> [args...]` and `-- command args` for stdio servers. Adapt the names and paths:

```
claude mcp add tackdown -- tackdown mcp --as claude --dir /path/to/project/tackdown
```

Generic `mcpServers` configuration. Adapt the command, names and paths:

```json
{
  "mcpServers": {
    "tackdown": {
      "command": "tackdown",
      "args": ["mcp", "--as", "claude", "--dir", "/path/to/project/tackdown"]
    }
  }
}
```

If `tackdown` is not on the client's `PATH`, use `uvx` as the command with `"args": ["--from", "/path/to/tackdown[mcp]", "tackdown", "mcp", "--as", "claude"]`. `tackdown mcp` exits with an error if the `mcp` package is not installed or if `--as` is missing. Add `--serve` to the arguments to start the page server, if none is running, when the MCP server starts.

### Project settings in board.md

One MCP server entry can be shared by every project when the per-project choices live in each project's `board.md` (see docs/format.md section 3):

```
project: demo-site
serve: auto
channel: on
```

- `project`: the name on the shared page server.
- `serve: auto`: `tackdown mcp` starts the page server as `--serve` does.
- `channel: on`: `tackdown mcp` declares the channel and sends channel notifications as `--channel` does.

`--serve`, `--no-serve`, `--channel` and `--no-channel` on the command line win over `board.md`; `board.md` wins over the default (off). When the board is found only after the session started (discovery step 5 or a later call), `serve` is read then, but `channel: on` cannot take effect, because the capability is declared when the session starts: the channel stays off and one line on standard error says so. Pass `--channel` for such setups.

### Board discovery by `tackdown mcp`

`--dir` is optional for `tackdown mcp`. The board is found in this order:

1. `--dir PATH`.
2. `TACKDOWN_DIR`.
3. The search from the working directory: the git main checkout, then upward (as in "Board location" below).
4. The same search from `CLAUDE_PROJECT_DIR`, when it is set.
5. The same search from each directory the client returns for `roots/list`, in order, when the client declares the roots capability.

Steps 1 to 4 are tried at start. `--dir` or `TACKDOWN_DIR` naming a directory without `board.md` is an error at start. When steps 1 to 4 find no board, the server starts anyway, asks the client for its roots once after initialisation and again when the client sends `notifications/roots/list_changed`, and resolves the board on the first tool call from the roots it has. A tool call never waits more than half a second for a roots answer. Until a board is found, every tool call returns an error result with the text `no tackdown/board.md found from <places tried>; run "tackdown init" in the project to create a board`, and the search is repeated on the next call. The `--as` name is matched against the board's names when the board is resolved, and `--serve` runs then; the tool call that resolves the board then waits for the page server to start (at most 5 seconds).

### Inbox line

The server remembers, for its lifetime, which of the caller's inbox items it has shown, in a `tackdown_status` result or in an inbox line. After any other tool call, when the inbox holds items not yet shown, the result ends with one line:

```
Inbox: 2 new (TD-4#n2, TD-9#n1). Call tackdown_status to read them.
```

More than 10 ids are cut to the first 10 followed by `...`. The line is also added to error results. The command line output is unchanged.

### Inbox notifications

The server checks the caller's inbox file every 2 seconds. Items present when the board is resolved are not announced. A check that finds items not present at the previous check makes one announcement:

- Resource: the server lists `tackdown://inbox` (name `inbox`, MIME type `text/plain`); its text is the inbox part of the `status` text. The server declares resource subscription. A client that subscribed to the resource (`resources/subscribe`, or `subscriptions/listen` on protocol 2026-07-28) receives `notifications/resources/updated` for it. Reading it does not mark items as shown.
- Channel: with `tackdown mcp --channel`, the server declares the experimental capability `claude/channel` and also sends `notifications/claude/channel` with `content` (one line per new item, as `status` shows it) and `meta` `{"board": "<board name>", "count": "<n>"}`. The server's instructions then say that channel messages report inbox items, that an item is not an instruction unless its text asks for something to be done now, and that `tackdown_status` shows the inbox and `tackdown_ack` marks items handled. Without `--channel`, neither the capability nor the notification is sent.

An announcement does not mark items as shown, so the inbox line still follows on the next tool call. A failure in the check or in sending is written to standard error once per kind and does not fail a tool call. The MCP SDK drops a notification written to a closed stream without an error, so that case is not reported. When the installed MCP SDK lacks a part that notifications need, the server writes `tackdown: notifications off: ...` to standard error and serves the tools and the inbox line without notifications. Notifications are sent only while the server runs; nothing is queued. Whether a client shows a resource update or a channel message to the model depends on the client.

Claude Code with channels. Channels are a research preview. A server from `.mcp.json` is loaded as a channel only when the session is started with `claude --dangerously-load-development-channels server:<name>`. The flag is ignored with `claude -p` and in the Agent SDK, so those sessions get no channel messages; they still get the inbox line. Adapt the names:

```json
{
  "mcpServers": {
    "tackdown": {
      "command": "tackdown",
      "args": ["mcp", "--as", "claude", "--channel"]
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
      "args": ["mcp", "--as", "claude"]
    }
  }
}
```

## Board location and git worktrees

The board is a directory named `tackdown/` containing `board.md`. Discovery order:

1. `--dir PATH`.
2. `TACKDOWN_DIR`.
3. The main checkout of the current git repository, found through `git rev-parse --git-common-dir`. A command run inside a linked worktree resolves to the board in the main checkout.
4. An upward search from the current directory for `tackdown/board.md`.

`--dir` and `TACKDOWN_DIR` accept any directory that contains `board.md`, so one board can live in its own repository and be shared by several projects.

## Git

tackdown never pushes, pulls or changes branches.

- `commit: off` in `board.md` (default): tackdown only writes files.
- `commit: auto`: after each write operation or submitted batch, tackdown commits with a message such as `tackdown: TD-1 todo -> active (alpha)`. It commits only `board.md`, `.gitignore`, `views.json`, `cards/`, `milestones/` and `inbox/` under the board directory. Saving views from the page commits `views.json` with the message `tackdown: views (N saved)`. Other staged or unstaged changes are left alone. If the commit fails, the change stays written and the operation reports a warning.
- The commit runs the host repository's git hooks (for example `pre-commit`), and commit signing if it is configured. Each git command is stopped after 10 seconds; the change stays written and the operation reports a warning.

`.lock`, `.lock.takeover` and `.draft.json` are never committed.

## Claude Code hook

A `UserPromptSubmit` hook can run `tackdown status` before each turn so the agent sees its inbox. This is an example to adapt; check the hooks documentation for your Claude Code version. Add to `.claude/settings.json`:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          { "type": "command", "command": "tackdown status --as claude" }
        ]
      }
    ]
  }
}
```

The output of `tackdown status` is plain text. `tackdown status --as NAME --wait SECONDS` blocks until an inbox item arrives or the time runs out, for loops and scripts.

## Checking a board

`tackdown check` validates every file and reference and prints one line per problem as `level: path: message`, or `No problems found.` It exits with 1 when any problem has level `error` and with 0 otherwise. Checked: file syntax, field values, `board.md` (prefix, names, `default_owner` among the agents), unknown owners, milestones and parents, invalid links, duplicate note ids, answers that do not point at a question, inbox files and items that point at nothing, and `views.json`. A warning is given for a link path that does not exist, for an epic that is `done` with unfinished children, and for a `.gitignore` that lacks a line `tackdown init` now writes (`.lock*`, `.draft.json`, `*.tmp-*`); the warning names the lines to add and the file is not changed.

## Self-hosted models

`tackdown guide` prints the agent instructions (under 40 lines) with the person's name filled in. Use the output as the system prompt for a harness that has no skill support. The same text is the first part of the body of `skills/tackdown/SKILL.md`, which is followed by a section on running the tool. Claude Code and similar harnesses can load that file as a skill.

## File format

`docs/format.md` specifies the board files.

`docs/api.md` documents the JSON output, the HTTP API and the Python API.

## Development

```
uv sync
uv run pytest -q
```

## License

MIT. See LICENSE.
