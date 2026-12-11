# Command line

Every operation is a shell command and an MCP tool with the same name and arguments. This page covers the commands, identity, where the board is found, git, and checks. The MCP server is described in [mcp.md](mcp.md) and the page in [page.md](page.md).

## Setting up a board

```
$ tackdown init
Created board at /path/to/project/tackdown
Next: tackdown --as NAME add "First task"
Then: tackdown serve

$ tackdown milestone add M1 "M1: first release" --state active --order 20
Added milestone M1: M1: first release (active, order 20)

$ tackdown --as claude add "Validate the config file on load" --type bug --priority high --milestone M1
Created TD-1
TD-1 type=bug state=todo priority=high milestone=M1 | Validate the config file on load

$ tackdown --as claude status
You are claude.
Cards: todo 1
Milestone M1 (active) 0% of 1: todo 1
Inbox (0): nothing to handle.
```

`init` creates `./tackdown/` unless `--dir PATH` is given. Every option is optional:

- `--name NAME`: the board name. Default: the name of the directory that holds the board directory (`project` above).
- `--prefix PREFIX`: the card id prefix. Default: derived from the name. Two or more words (split at every character that is not a letter or digit): the first character of each of the first four words; one word: its first two characters; upper-cased. `TD` when the result does not start with an ASCII letter, contains a character other than ASCII letters and digits, or is shorter than two characters. `my-project` gives `MP`, `tackdown` `TA`, `table formatter v2` `TFV`, `2048` `TD`.
- `--agents A,B`: agent names to list now. Default: none; an agent is added when it first acts (see Identity).
- `--default-agent NAME`: the default agent, one of `--agents`. Default: not set; the default agent is then the first agent. `--default-owner` is accepted as its former name and is not shown in the help.
- `--human NAME`: the person's name. Default: `user`.

With `--agents`, the `Next:` line names the default agent in place of `NAME`. Output of every operation is compact plain text; `--json` prints the same data as JSON; [api.md](api.md) lists the keys.

## Operations

The command line and the MCP tools are generated from one table. Names and arguments are the same on both. In a shell, `id`, `title`, `text` and `items` are positional and every other argument is `--name VALUE`. As MCP tools the names are prefixed `tackdown_` and every argument is a string.

| Operation | Purpose | Arguments |
|---|---|---|
| `status` | Show the board summary and your inbox. Start here. | none (shell only: `--wait SECONDS`) |
| `list` | List cards, one line each. Done cards and epics are hidden unless you filter for them. | `state`, `type`, `assignee`, `milestone`, `parent`, `label`, `mine`, `offset`, `count` |
| `show` | Show one card with its notes. | `id` (required), `all` |
| `add` | Create a card. Returns the new card id. | `title` (required), `type`, `body`, `milestone`, `parent`, `priority`, `assignee`, `prefix`, `links` |
| `edit` | Change fields of a card. Moving a card to blocked needs a note saying what it waits on. | `id` (required), `state`, `title`, `priority`, `assignee`, `milestone`, `parent`, `labels`, `links`, `next`, `body`, `note` |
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
- `--owner` is accepted as a former name of `--assignee` on `list`, `add` and `edit`; it is not shown in the help.
- `edit` accepts `none` to clear `assignee`, `milestone`, `parent`, `labels`, `links` and `next`. An empty argument means not given.
- `labels`, `links` and `items` are comma-separated.
- `links`: paths relative to the repository root (the git top level that holds the board directory, or the board directory's parent outside git) and `http://` or `https://` URLs, for example `docs/export-plan.md,shots/report.png,https://example.org/spec`. A path may not be absolute, start with `~`, contain a `..` or `.` segment, or point inside `.git`; spaces, commas, quotes, brackets and backslashes are refused. A path that does not exist is accepted with a warning. `show` lists the links.

An error is one line: what was wrong, then the accepted values or the nearest ids. Exit code 2 is a bad request; exit code 1 is a board problem.

```
$ tackdown --as alpha edit TD-1 --state blocked
error: a blocked card needs a note: say what it is waiting on
$ tackdown list --state nope
error: invalid state 'nope': use one of todo, active, blocked, verify, done
```

Commands that are not operations: `init`, `serve`, `mcp`, `check`, `watch`, `guide`, `skill`, `milestone add`, `milestone edit`. `milestone add ID TITLE` and `milestone edit ID` take `--title` (edit only), `--state`, `--order` and `--body`.

`status` lists epics that have no milestone under `No milestone`. `list` and `status` report files they cannot read under `Problems`.

## Identity

Operations that write, and `ack`, need an identity. There is no default on the command line.

- Shell: `--as NAME` on the command, or `TACKDOWN_AGENT=NAME` in the environment.
- MCP: `tackdown mcp --as NAME`, else `TACKDOWN_AGENT`, else the name the MCP client sends; see [mcp.md](mcp.md). The server also starts the shared page server unless `serve: off` is set in `board.md` or `--no-serve` is given; the other commands never start a server on their own. Tools take no identity argument.
- `status` and `list` run without an identity; `status` then omits the inbox.
- `NAME` is matched against the person's name and the agents in `board.md` without regard to case. A name that is not there is added to `agents` (lower-cased) by the first operation that uses it: any write, `ack`, `status`, `list --mine`, `status --wait` and `watch`. With `commit: auto` that change is committed on its own, `board.md` alone, as `tackdown: agent NAME joined`. The result does not mention it. The name is added only when the operation succeeds. When the board cannot be written (read-only directory, the lock held for more than 2 seconds), an operation that only reads (`status`, `list`, `watch`) runs under the name without adding it and the next operation tries again; an operation that writes fails with its usual error.
- A valid name is 1 to 40 characters from `a-z 0-9 . _ -`, starting with a letter or digit, and not `none` or `all`. Any other name is refused with one line naming this rule.
- `assignee` values and filters still need a known name, and `@name` in a note notifies only a known name. Acting is the only way a name is added, besides editing `board.md`.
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

`tackdown check` validates every file and reference and prints one line per problem as `level: path: message`, or `No problems found.` It exits with 1 when any problem has level `error` and with 0 otherwise. Checked: file syntax, field values, `board.md` (prefix, names, `default_agent` among the agents), unknown assignees, milestones and parents, invalid links, duplicate note ids, answers that do not point at a question, inbox files and items that point at nothing, and `views.json`. A warning is given for a link path that does not exist, for an epic that is `done` with unfinished children, for an agent in `agents` that has no assigned card, has written no note and has no inbox items (`agent NAME has no assigned card, has written no note and has no inbox items`), and for a `.gitignore` that lacks a line `tackdown init` now writes (`.lock*`, `.draft.json`, `*.tmp-*`); the warning names the lines to add and the file is not changed.

## Watching the inbox

`tackdown watch --as NAME` reads the inbox of `NAME` every 2 seconds and prints one line to standard output for each item it has not printed before, until it is stopped. Each line is flushed as it is written and is self-contained: `<item id> from <sender>, <time> | <summary>`, the form `status` uses for an item outside a submitted batch, also for items of a batch. Control characters (ESC, CR, LF, tab and the rest of C0 and C1) are printed as spaces; `--json` keeps the text as it is:

```
$ tackdown watch --as alpha
TD-6#n2 from user, 2026-12-11T06:40:12Z | answer: Retry a 409 once, then report it.
```

- Items already in the inbox when it starts are not printed; `--all` prints them first, in inbox order.
- `--json` prints one JSON object per line with the keys of an inbox item in `status --json` (`id`, `time`, `sender`, `batch`, `summary`).
- Each item id is printed once per run, also when the item is acknowledged and later items arrive. Nothing else is written to standard output.
- It needs an identity, as the operations do, and adds a new agent name to `board.md` like them (see Identity). It never acknowledges items and writes nothing else to the board.
- SIGINT, SIGTERM and a closed standard output end it with exit code 0. A pass that cannot read the inbox is retried on the next pass without output. When `board.md` is missing on three passes in a row it writes one line to standard error and exits with 1.

`tackdown status --as NAME --wait SECONDS` is the one-shot form: it returns when an item is in the inbox or the time runs out.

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
