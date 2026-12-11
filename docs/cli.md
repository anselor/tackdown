# Command line

Every operation is a shell command and an MCP tool with the same name and arguments. This page covers the commands, identity, where the board is found, git, and checks. The MCP server is described in [mcp.md](mcp.md) and the page in [page.md](page.md).

## Setting up a board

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
```

`init` creates `./tackdown/` unless `--dir PATH` is given. `--human NAME` sets the person's name; the default is `user`. Output of every operation is compact plain text; `--json` prints the same data as JSON; [api.md](api.md) lists the keys.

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

Commands that are not operations: `init`, `serve`, `mcp`, `check`, `guide`, `skill`, `milestone add`, `milestone edit`. `milestone add ID TITLE` and `milestone edit ID` take `--title` (edit only), `--state`, `--order` and `--body`.

`status` lists epics that have no milestone under `No milestone`. `list` and `status` report files they cannot read under `Problems`.

## Identity

Operations that write, and `ack`, need an identity. There is no default.

- Shell: `--as NAME` on the command, or `TACKDOWN_AGENT=NAME` in the environment.
- MCP: the server is started with `tackdown mcp --as NAME`. It also starts the shared page server unless `serve: off` is set in `board.md` or `--no-serve` is given; the other commands never start a server on their own. Tools take no identity argument.
- `status` and `list` run without an identity; `status` then omits the inbox.
- `NAME` must be the person's name or an agent listed in `board.md`.
- The person uses the same commands with `--as` set to the `human` name.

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

## Checking a board

`tackdown check` validates every file and reference and prints one line per problem as `level: path: message`, or `No problems found.` It exits with 1 when any problem has level `error` and with 0 otherwise. Checked: file syntax, field values, `board.md` (prefix, names, `default_owner` among the agents), unknown owners, milestones and parents, invalid links, duplicate note ids, answers that do not point at a question, inbox files and items that point at nothing, and `views.json`. A warning is given for a link path that does not exist, for an epic that is `done` with unfinished children, and for a `.gitignore` that lacks a line `tackdown init` now writes (`.lock*`, `.draft.json`, `*.tmp-*`); the warning names the lines to add and the file is not changed.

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

## Skill and guide

`tackdown guide` prints the agent instructions (under 40 lines) with the person's name filled in. Use the output as the system prompt for a harness that has no skill support. `tackdown skill` prints the agent skill: the same text followed by a section on running the tool. Where harnesses read skills from is listed in [mcp.md](mcp.md).
