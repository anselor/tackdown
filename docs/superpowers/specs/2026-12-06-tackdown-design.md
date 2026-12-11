# tackdown design

Date: 2026-12-06
Status: draft for owner approval

## 1. Intent

tackdown is a local task and progress tracker shared by a person and one or
more AI agents working in a project repository.

- Board state is plain Markdown files with front matter, stored in the project
  repository, so git records history as readable diffs.
- Agents read and change the board through a small set of commands. They do
  not edit board files directly.
- A localhost web page shows a kanban board, a roadmap, and an inbox. The
  person can queue a limited set of actions and submit them as one batch.
- The command set, argument shapes, and output sizes are chosen so that
  self-hosted models of about 27B parameters can use it reliably.

It replaces an ad-hoc tracker in another project (one 362 KB `status.json` with 259 tasks, a 2 KB `update.py`, and a static
page). That tracker's problems drive this design: one large file that small
models cannot rewrite safely, noisy diffs, free-text categories that drifted,
and blocked work recorded only in prose.

## 2. Goals, non-goals, anti-goals

Goals

- One small file per card. Stable field order and append-only notes so diffs
  are small.
- Fixed lists for card type, state, and priority.
- Milestones and epics with progress percentages and colour-coded bars.
- Multi-agent: every card has an assignee; agents and the person can address each
  other with `@name`; each recipient has an inbox.
- Limited user actions from the web page, queued and submitted as a batch.
- Three ways in, one code path: Python API, command line, MCP tools. A short
  skill file tells agents how to use it.
- Core runs on the Python standard library only.

Non-goals (first version)

- Replacing GitHub or GitLab issues. No sync with them.
- Authentication, user accounts, or remote hosting. The server binds to
  localhost.
- Merging boards that diverged on different branches. One checkout is the
  writer.
- File attachments. Cards link to files with ordinary Markdown links.
- Time tracking, estimates, sprints, custom fields, custom states.
- Nested epics. Hierarchy is one level: epic, then cards.

Anti-goals

- A tool surface large or loose enough that a small model picks the wrong
  tool or sends malformed arguments.
- A hidden database. If the files and the tool disagree, the files are right.
- A build step or external web assets for the page.

## 3. Constraints

- Python 3.11 or newer. Core has no third-party dependencies.
- MCP support is an optional extra (`tackdown[mcp]`) using the official `mcp`
  package.
- The page is one HTML file with inline CSS and JavaScript, shipped inside the
  package. No CDN requests.
- Works on Linux, macOS, and Windows (file locking must be portable).
- The names `tackdown` (PyPI, npm, system command) were free on 2026-12-06.
  `tack` and `tackboard` are taken; `tackboard` is an existing SQLite-backed
  agent task board and must not be confused with this project.

## 4. Approaches considered

A. One program with thin layers (chosen). A Python module does every read and
   write. The command line and the MCP server are wrappers over it. Agents
   with a shell use commands; MCP-only agent loops use tools; hooks and
   scripts can call either. Cost: three surfaces to keep consistent, mitigated
   by generating the command line and MCP tools from one table of operations.

B. MCP server only. One long-running process owns the board and serves the
   page. Rejected: nothing works unless the process is running and the harness
   speaks MCP; no terminal or hook use.

C. Skill only. Document the format and let agents edit files. Rejected: small
   models produce malformed files and nothing validates them.

The owner chose A, with these additions: standard `---` front matter, an
HTML/JavaScript page with auto refresh, an importable Python API, and a skill
file.

## 5. Board location

- The board is a directory named `tackdown/` in the project repository.
- Discovery order: `--dir` option, `TACKDOWN_DIR` environment variable, then
  the main checkout of the current git repository (found through
  `git rev-parse --git-common-dir`, so a command run inside a worktree still
  resolves to the main checkout), then an upward search for
  `tackdown/board.md` from the current directory.
- Because discovery accepts any path, a board can instead live in its own
  repository shared by several projects. Nothing else changes.

Layout:

```
tackdown/
  board.md              board settings and headline summary
  milestones/M1.md      one file per milestone
  cards/TD-17.md        one file per card
  inbox/alpha.md        unhandled items for one recipient
  .gitignore            ignores .lock and .draft.json
  .lock                 write lock (not committed)
  .draft.json           the person's unsubmitted queue (not committed)
```

## 6. File format

### 6.1 Front matter subset

Every file starts with a `---` block. Only this subset is accepted:

- `key: value` on one line. Keys are lowercase letters and underscores.
- Values are a plain scalar, a double-quoted string with JSON escapes, or an
  inline list `[a, b, c]` of plain scalars.
- No nesting, no multi-line values, no anchors, no comments.

The writer emits keys in the fixed order given below, always double-quotes
`title`, and preserves unknown keys after the known ones. The result is valid
YAML for other tools. The reader reports the file and line of any violation.

### 6.2 board.md

```
---
name: "Demo"
prefix: WM
human: user
agents: [claude, codex, alpha, beta]
default_agent: claude
commit: off
---
Free text headline shown at the top of the page: readiness, current focus,
blockers.
```

- `prefix`: default id prefix for new cards. A card may be created with
  another prefix (`--prefix UX`); ids are `PREFIX-N`, N counting up per
  prefix.
- `human`: the name the person is addressed by (`@user`).
- `agents`: the fixed list of agent names. Assignees and `@mentions` must be the
  human or a listed agent.
- `default_agent`: receives items for cards that have no assignee.

Section 20 makes `agents` and `default_agent` optional, adds agents when they
first act, and defines the default agent.
- `commit`: `off` (default) or `auto`. See section 10.

### 6.3 Milestone file

```
---
id: M1
title: "M1: first release"
state: active
order: 20
---
Optional description.
```

`state` is `planned`, `active`, or `released`. The roadmap sorts by `order`.

### 6.4 Card file

```
---
id: TD-17
title: "Retry failed uploads"
type: bug
state: verify
priority: high
assignee: alpha
milestone: M1
parent: TD-3
labels: [config, cli]
created: 2026-12-06T14:00:00Z
updated: 2026-12-06T15:10:00Z
---
Description in Markdown. The first paragraph is the summary shown on the
expanded card.

## Next

One or two lines: the next step.

## Notes

### n1 2026-12-06T14:02:00Z alpha question
Should error E409 also be retried?

### n2 2026-12-06T15:10:00Z user answer n1
No, keep that one. @beta please confirm.

### n3 2026-12-06T15:10:00Z user change
priority normal -> high
```

Fields

| Field | Values | Required |
|---|---|---|
| `type` | `epic`, `feature`, `bug`, `task` | yes |
| `state` | `todo`, `active`, `blocked`, `verify`, `done` | yes |
| `priority` | `low`, `normal`, `high`, `urgent` | yes, default `normal` |
| `assignee` | human or agent name | no |
| `milestone` | milestone id | no |
| `parent` | id of a card of type `epic` | no; not allowed on an epic |
| `labels` | list of short lowercase words | no |

Sections

- Description: everything between the front matter and the first of
  `## Next` / `## Notes`.
- `## Next`: optional.
- `## Notes`: append-only. Each note is a `###` heading
  `n<seq> <UTC timestamp> <author> <kind> [<ref>]` followed by its text.
  Kinds: `note`, `question`, `answer` (ref = the question's note id),
  `change` (written by the tool when a submitted batch or an assignee change
  alters a field).
- In description and note text, a line that starts with `#` is stored with a
  leading backslash so it cannot be read as a section or note heading.

Derived values (never stored)

- A question is open until an `answer` note references it.
- A question or note is addressed to every mention in its text. A question
  with no mention is addressed to the human.
- A mention is `@name` where `name` is the human or a listed agent
  (case-insensitive), the `@` is at the start of a line or follows whitespace
  or an opening bracket, and the text is outside code spans and code blocks.
  Any other `@word` is plain text and is never refused. When an `@word` is
  within two edits of a known name, the operation succeeds and its output
  (and the Pending panel) carries a warning: `@klipr is not a known name; did
  you mean @alpha?`
- Milestone progress: non-epic cards in the milestone, counted by state.
  Percentage = done / total. Epic progress: the same over its children.
- Epics: an epic's `state` is set by hand like any other card. Epics are
  left out of board columns, of `status` counts, of progress
  totals, and of `list` unless `type=epic` is asked for. A child may be in a
  different milestone from its epic: a milestone bar counts cards by their
  own milestone, an epic bar counts the epic's children, and an epic is
  listed on the roadmap under its own milestone. `check` warns when an epic
  is `done` with children that are not.
- A card "needs you" when it has an open question addressed to the human.

Field history is not duplicated in the file. Git history is the record of
state changes; notes carry the conversation and the reasons.

## 7. Operations

One table of operations defines the Python API methods, the commands, and the
MCP tools. Names and arguments are the same on all three.

Identity: `--as NAME` or `TACKDOWN_AGENT`. The MCP server is started with
`tackdown mcp --as NAME`, so a model never passes its own name (section 20.3
adds the MCP client's name as a fallback). Operations
that write are refused without an identity; there is
no default. The person uses the same commands with `--as` set to the `human`
name and may run any operation from a terminal.

| Operation | Purpose |
|---|---|
| `status` | Headline, counts by state, milestone percentages, and every unhandled item in the caller's inbox, grouped by batch. Without an identity the inbox part is omitted. |
| `list` | One line per card, `ID type=T state=S priority=P [assignee=A] [milestone=M] \| title`; `assignee=` and `milestone=` are omitted when unset. Sorted by priority then id. Filters: state, type, assignee, milestone, parent, label, `mine`. Paging: `offset` (default 0) and `count` (default 30); the last line gives the total and the offset for the next page. `done` cards are excluded unless asked for. |
| `show ID` | Full card. The header is `ID \| title`, then `type=… state=… priority=… assignee=… milestone=…`, then `parent=… labels=a,b updated=…`; an unset value prints `none`. Notes limited to the last 10 unless `all` is set. |
| `add` | Create a card: title, type, optional body, milestone, parent, priority, assignee, prefix. Returns the new id. |
| `edit ID` | Change any of: state, title, priority, assignee, milestone, parent, labels, next, body, with an optional `note` recorded alongside. Setting state to `active` sets the assignee to the caller if the card is unassigned. Setting state to `blocked` requires a note saying what it waits on. Changing the assignee writes a `change` note and puts an item in the old and new assignees' inboxes. An empty string for an argument means "not given". |
| `note ID TEXT` | Add a note. `kind` is `note` (default), `question`, or `answer`; an answer takes `to` = the question's note id. |
| `ack` | Mark inbox items handled: item ids, or `all`. |

There is no operation that picks a card for the agent. What to work on is
decided between the person and the agent; `list` with `mine` gives the agent
its cards in priority order.

Human-facing commands that are not MCP tools: `init`, `serve`, `mcp`,
`check` (validate every file and reference; non-zero exit on any problem),
`guide` (print the short agent instructions), and milestone management
(`milestone add/edit`).

Rules for all operations

- Ids, states, types, and names are matched case-insensitively.
- Default output is compact plain text. `--json` gives the same data as JSON.
- An error is one line: what was wrong, then the accepted values or the
  nearest matching ids. Exit code 2 for a bad request, 1 for a board problem.
- Every write takes the board lock, validates, writes through a temporary
  file and `os.replace`, and updates `updated`.
- A write that would leave a dangling reference (unknown assignee, milestone,
  parent) is refused.
- MCP tool arguments are flat strings and fixed-choice strings only. Lists are
  passed as comma-separated strings. Each tool description is at most two
  sentences.

Python API: `from tackdown import Board`; `Board.find()` or `Board(path)`;
one method per operation, returning plain dataclasses.

## 8. Inboxes and the submitted batch

### 8.1 Inbox files

`inbox/<name>.md` holds only the unhandled items for one recipient (an agent
or the human), one line each:

```
- TD-17#n3 2026-12-06T15:10:00Z user batch change: priority normal -> high
```

Fields: item id, time, sender, `batch` or `-`, one-line summary. The item id
is the card id and note id; every item points at exactly one note, so no
counter is stored anywhere. Items from one Submit share the same sender and
timestamp and are marked `batch`; that pair identifies the batch. Details
stay in the card. `ack` takes item ids (or `all`) and deletes the lines;
acknowledging an id that is not present is reported and changes nothing. The file is
created on first use and may be empty.

An item is created for a recipient when

- a note or question mentions them,
- a question with no mention is asked (goes to the human),
- a question they asked is answered,
- a submitted batch changes a card assigned to them (or an unassigned card, for the
  default agent),
- a card is handed to them or taken from them.

Answering a question removes the matching item from the answerer's inbox.

Section 15.1 replaces these rules; section 20.5 changes where what the person
writes goes when nobody is addressed.

### 8.2 The person's queue

The page lets the person queue three kinds of action against a card:

- set priority,
- answer an open question,
- add a note (which may contain `@mentions`).

Queued actions are stored by the server in `.draft.json` and shown in a
Pending panel where each can be edited or deleted. Nothing on the board
changes while actions are pending; cards show a pending mark.

On Submit, under one lock:

1. Each action is validated against the current board. If any fails (for
   example the question was answered meanwhile), nothing is applied and the
   panel shows which action failed and why.
2. The tool applies every action to the card files itself: priority changes
   are written with a `change` note, answers and notes are appended.
3. One timestamp is used for every note in the batch, and an inbox item is written for each affected
   recipient, as in 8.1.
4. `.draft.json` is emptied.

Agents are notified by the inbox, not asked to apply the changes. The board
is correct as soon as Submit returns, whichever model is on the other end.

### 8.3 Notification

- Pull: `status` at the start of a turn. This is all a simple agent loop needs
  and is what the skill file instructs.
- Wait: `tackdown status --wait SECONDS` blocks until an item arrives or the
  time runs out, for loops and hooks.
- The documentation includes a Claude Code hook recipe that runs
  `tackdown status` and injects any items. Hooks are documentation, not core.

## 9. Web page

`tackdown serve [--port 8765] [--host 127.0.0.1]`, built on `http.server`.

Endpoints: `GET /api/board` (settings, milestones, all cards without notes,
inbox counts), `GET /api/card/<id>`, `GET /api/version` (a token that changes
when any board file changes), `GET/POST/PUT/DELETE /api/draft`,
`POST /api/submit`, `POST /api/ack` (human's inbox only). The page polls `/api/version` every 2 seconds and reloads
data only when the token changes. Open overlays and scroll position survive a
reload of data.

Views

- Board. Columns `todo`, `active`, `blocked`, `verify`, `done`. Filters for
  milestone, type, assignee, label, and text. A progress bar for the selected
  milestone. The Done column shows the 10 most recently updated cards with a
  link to the rest, and has a toggle that collapses it to a thin strip so the
  other columns widen. The toggle state is remembered in the browser.
- Card, three levels. Small: id, type dot, title, priority, assignee, needs-you
  and pending marks. Expanded in place: summary paragraph and `Next`. Overlay:
  full description, notes, open questions, and the three user actions.
- Roadmap. Milestones in order, each with a segmented bar coloured by state
  and a percentage, and its epics beneath with their own bars. Clicking a
  milestone or epic opens the board filtered to it.
- Inbox. Open questions addressed to the human, other items for the human,
  and submitted items agents have not acknowledged yet. Each of the human's
  own items has a Dismiss button, which acknowledges it at once (it is not
  queued, since it changes only the human's inbox).
- Pending panel with the Submit button, visible on every view when non-empty.

Epics are not shown in columns. Type colours and state colours are fixed and
shared by cards, bars, and the legend. Markdown is rendered by a small
built-in renderer (paragraphs, lists, code, links, emphasis) with all HTML
escaped.

```
 tackdown · demo                   [Board] [Roadmap] [Inbox 2]   Pending (3) [Submit]
 Milestone: M1 v   Type: all v   Assignee: all v       M1 ########===--- 62%
 --------------------------------------------------------------------------------
 TODO (10)        ACTIVE (13)       BLOCKED (2)      VERIFY (28)      DONE (208) [<]
 +-------------+  +-------------+   +-------------+  +-------------+  +----------+
 |o TD-17  bug |  |o TD-5   task|   |o TD-10  feat|  |o TD-15  feat|  | latest 10|
 |Retry uploads|  |Date parsing |   |Export tests |  |Install guide|  +----------+
 |^high   alpha|  |        beta |   |? needs you  |  |        beta |
 +-------------+  +-------------+   +-------------+  +-------------+
```

## 10. Git

- tackdown never pushes, pulls, or changes branches.
- `commit: off` (default): tackdown only writes files. The person or agents
  commit them.
- `commit: auto`: after each write operation or submitted batch, tackdown
  commits only the paths under the board directory, with a message such as
  `tackdown: TD-17 active -> verify (alpha)`. Other staged or unstaged
  changes in the repository are left untouched.

## 11. Use by self-hosted models

- Seven tools, flat arguments, fixed-choice values, short descriptions.
- `list` pages at 30 by default and says how to get the rest; a model with a
  large context can ask for more in one call.
- Errors name the accepted values.
- `tackdown guide` prints agent instructions of at most 40 lines for harnesses
  that take a system prompt rather than skills.
- Acceptance check: a script under `evals/` runs `llm-agent-py` with the
  tackdown MCP server against a temporary board for `qwen3.8-27b`,
  `gemma-4-31b`, `glm5.3-flash`, and `gpt-oss-120b`
  (an OpenAI-compatible endpoint named on the command line). Scenarios: start a named card;
  ask a question; read an inbox batch and acknowledge it; finish a card with a
  note; create a bug under an epic. Each scenario is judged by the resulting
  board files, and each runs 5 times per model. Target: every scenario passes
  at least 4 of 5 on at least two of the models. Tool names, descriptions, and
  error text are adjusted until it does. The script is a development aid and
  not a dependency of the package.

## 12. Packaging

- Repository: `~/source/tackdown`. Package and command: `tackdown`.
- `pyproject.toml` with a `tackdown` console script and an `mcp` extra. Run
  with `uv tool install` or `uvx`.
- `skills/tackdown/SKILL.md`: when to use the board, the seven operations, the
  start-of-turn routine (`status`), and a statement that board
  files are not edited by hand.
- `docs/format.md`: the file format specification from section 6 as a
  standalone reference.
- Tests with `pytest` (development dependency): format round-trip, every
  operation, validation refusals, lock behaviour under concurrent writers,
  submit atomicity, HTTP endpoints.
- An import script: a one-off script that converts the earlier tracker's
  `status.json` into a tackdown board, used as a realistic 259-card fixture
  for the page. Not part of the installed package.

## 13. Decisions

Confirmed by the owner on 2026-12-06: `list` pages with `offset` and `count`;
state changes go through `edit` (no `move`); the inbox is part of `status`
(no `inbox` operation); there is no `next` operation; Submit applies the
person's changes directly and agents are only notified.

Made by the designer, not yet confirmed by the owner:


2. Field history is left to git; only notes are stored in the card.
3. Board directory is named `tackdown/` and is visible, not a dot directory.
4. `commit` defaults to `off`.
5. `blocked` is a manual state with a required note. There is no
   `blocked_by` field (dropped together with `next`, its only user).
7. The import script for the earlier tracker is included as a fixture tool.
8. Identity is never defaulted; the person passes `--as` like an agent.
9. Unknown `@words` are plain text with a near-miss warning, not an error.
10. Inbox items are identified by card and note id; no stored counters.
11. Epic state is manual; epics are excluded from columns and counts.
12. Dismissing an item in the human's inbox is immediate, not queued.
13. Licence is not chosen. Nothing is published to PyPI or GitHub as part of
   this work.

## 14. Left to the builder

- Module layout inside the package.
- The portable locking mechanism and stale-lock handling.
- Exact plain-text layouts for `list`, `show`, and `status`.
- The change-token computation for `/api/version`.
- Colours, spacing, and typography of the page within the layout above.
- How the operation table generates the command line and MCP tool schemas.

## 15. Addendum 2026-12-07

Decided with the owner after the first build was tried. Where this section differs from sections 1 to 14, this section applies.

### 15.1 Inbox routing (replaces the recipient rules of 8.1)

A note, an edit or a submitted action creates an inbox item for:

1. every valid `@mention` in its text;
2. the author of the question, when the note is an answer;
3. the new assignee, when an edit changes the assignee, and the previous assignee when the card was `active`;
4. the card's assignee, only when the card is `active` before or after the write.

Every item points at a note. An edit that changes the state, made by someone other than the card's assignee, writes a `change` note so that rule 4 can apply. Mentions notify only in notes, not in a card's description or next step.

The author never receives an item. A question that reaches nobody by rules 1 to 4 goes to the person; if the person wrote it, to the card's assignee, else to `default_agent`. Any other note or change that reaches nobody creates no item; it is on the card. (Replaced by 20.5 for everything the person writes.)

"Needs you" on the page is unchanged: an open question addressed to the person by mention or by the fallback.

### 15.2 Guide stance

An inbox item reports that a card changed. It is not an instruction. The agent reads it, replies when it is a question or a mention, and acknowledges it. The agent changes a card or starts work because of an item only when its text asks for something to be done now. The wording is tuned with the local-model check, which gets two inbox scenarios: an informational item (nothing but the acknowledgement changes) and an imperative item (exactly the requested change is made).

### 15.3 Card links

- Front matter key `links`: a list. Each entry is a path relative to the repository root, or an `http://` or `https://` URL. The repository root is the git top level containing the board directory, or the board directory's parent outside git.
- A path may not be absolute, start with `~`, contain a `..` segment, or point inside `.git`. A path that does not exist is a warning.
- `add` and `edit` take `links` (comma-separated; `none` clears), like `labels`. `show` lists them.
- The server serves `GET /files/<path>` read-only, and only for a path that is in some card's `links` or is the target of a relative Markdown link in some card's description, next step or notes. The resolved file must be inside the repository root. Responses carry `X-Content-Type-Options: nosniff` and `Content-Security-Policy: sandbox`. Size limit 20 MB. Anything else is 404.
- The overlay shows a Links section: images inline (png, jpg, gif, webp, svg through an image element), Markdown and plain text files rendered in place on request with the page's own renderer, other files and URLs as links that open in a new tab. Relative Markdown links in card text point at `/files/`.
- No upload and no editing.

### 15.4 Saved views

- A view is a name and a set of board filters: milestone, type, assignee, label, text, epic, grouping.
- Views are stored in `views.json` in the board directory: a JSON list of `{"name": ..., "filters": {...}}`. At most 50 views; a name is 1 to 40 characters and unique. The file is written atomically under the board lock, included in auto-commit, and validated by `check`.
- `/api/board` returns `views`. `PUT /api/views` replaces the list.
- The board shows the views as a row of chips. One click applies a view; clicking another switches; clicking the active one clears the filters. "Save view" stores the current filters under a name; a saved chip can be renamed or deleted. One chip per card type drawn on the board (feature, bug, task) is built in and not stored.
- Agents do not use views. No operation reads or writes them.

### 15.5 Grouping

The board has a "Group by" control: none, epic, milestone. With a grouping, the board is drawn as horizontal bands, one per epic or milestone, each with the five state columns. A band header shows the title, a progress bar with percentage, and collapses the band; for an epic it opens the epic's overlay. Cards with no epic or milestone are in a last band. The choice is kept in the browser and can be part of a saved view. The Done column rules of section 9 apply per band.

### 15.6 Other changes since section 14

- The import script of section 12 is not part of the repository.
- Licence: MIT.
- Page requests time out after 8 seconds and show that the server is not responding.

## 16. Addendum 2026-12-08: shared page server

Decided with the owner. Where this section differs from earlier sections, this section applies.

One page server per user hosts the boards of every registered project. The CLI, the MCP server and the Python API do not use it: they keep reading and writing the board files directly. The page server only serves the page and applies what the person submits from it.

### 16.1 Registry

- Location: `registry.json` in the per-user state directory. The directory is `$TACKDOWN_STATE_DIR` when set; otherwise `$XDG_STATE_HOME/tackdown` or `~/.local/state/tackdown` on Linux, `~/Library/Application Support/tackdown` on macOS, `%LOCALAPPDATA%\tackdown` on Windows. It is created on first use with user-only permissions where the platform has them. The registry is never inside a repository and nothing in a board directory refers to it.
- Content: `{"server": {"pid", "host", "port", "token", "started"} or null, "projects": [{"name", "dir", "group"}]}`. `dir` is the absolute, resolved board directory.
- Writes take a lock file in the state directory (the same lock mechanism as a board) and replace the file atomically. A registry that cannot be parsed (not JSON, or not an object at the top level) is treated as empty and rewritten on the next write; the unreadable file is kept beside it as `registry.json.bad`. In a registry that can be parsed, unknown keys are kept, an invalid `server` entry is read as null, and only invalid project entries are dropped.
- Project name: the name of the directory that contains the board directory, lower-cased, with every character outside `a-z 0-9 . _ -` replaced by `-`; empty or dot-only results become `project`. When another registered directory already has the name, the name of the later one is formed by the rule in 19.2. Registering a directory that is already registered keeps its name while its wanted name is unchanged (19.3).
- A project whose directory no longer holds a `board.md` is not served and is removed by the next registry write.

### 16.2 Server

- Default port: 8737. Default host: `127.0.0.1`. The Host check and the non-loopback warning of the first build stay.
- Routes: `/p/<name>/` is the page for one project; that project's API and files are under `/p/<name>/api/...` and `/p/<name>/files/...` and behave as before. `/` redirects to the project when exactly one is served, otherwise it lists the served projects (name, board name, directory, counts per state) with links. An unknown name gives 404 with the JSON error body on `api` paths. `/p/<name>` without the final slash redirects to the form with it.
- `GET /api/server` returns `{"tackdown": <version>, "pid", "projects": [names]}`. This is the health check: a server is live when this answers with a `tackdown` key and the `pid` in the registry.
- `POST /api/server/stop` with the registry `token` in the `X-Tackdown-Token` header shuts the server down; any other token gives 403. The token is random, made at each start.
- The server reads the registry on each request that needs the project list, so a project registered later is served without a restart.
- At start, after the port is bound, the server writes its `server` entry. At exit it clears the entry when the entry is still its own. The bound port is what makes the server single: a second server on the same port fails to bind and exits with an error.
- The server never stops on its own.

### 16.3 Commands

- `tackdown serve`: registers the project, then, when a live server exists, prints the project's URL and exits 0; otherwise runs the server in the foreground. `--port` and `--host` apply only when this command starts the server; when a live server exists on another port, the URL of the live server is printed with a note that the options were not used.
- `tackdown serve --detach`: the same, but a new server is started as a detached background process and the command returns when the health check passes (5 seconds at most; failure is an error naming the log file). Output of a detached server goes to `server.log` in the state directory.
- `tackdown serve --stop`: stops the live server; says so when none is running. `tackdown serve --status`: prints the server URL or that none is running, and the registered projects with their URLs. Both work outside a project.
- `tackdown serve --unregister`: removes this project from the registry.
- `tackdown serve --solo`: serves only this board in the foreground, with the same routes, without reading or writing the registry. `--port` is required with `--solo`.
- `tackdown mcp --serve`: before serving MCP, does what `tackdown serve --detach` does. Any failure (state directory not writable, port in use by another program, server not answering) is written to standard error as one line and MCP starts normally. Nothing is written to standard output.
- With `--json`, `serve` in its non-foreground forms prints one JSON object (`url`, `started`, `projects`).

### 16.4 Page

- Every request URL the page makes, and every `/files/` URL the server puts in a response, is under the project's prefix.
- Browser storage keys include the project name, so filters, grouping and collapsed state are per project.
- The header shows the project name. When more than one project is served it is a link to `/`.

### 16.5 Limits

- One registry and one server per user account on a machine. A second server on another port is possible only with `--solo` or another `TACKDOWN_STATE_DIR`.
- A detached server keeps running after the agent that started it exits, until `tackdown serve --stop` or the end of the session or machine.

## 17. Addendum 2026-12-08: MCP board discovery and inbox notices

Decided with the owner. Where this section differs from earlier sections, this section applies.

### 17.1 Board discovery by `tackdown mcp`

- No option names the project. The board is found in this order: `--dir`; `TACKDOWN_DIR`; the search from the working directory (git main checkout, then upward); the same search from `CLAUDE_PROJECT_DIR` when that variable is set; the same search from each directory the client returns for `roots/list`, in order, when the client declares the roots capability.
- The first four are tried at start. When they find no board the MCP server still starts, asks for roots after initialisation, and resolves the board on the first tool call. When no board is found, every tool call returns an error result with the text `no tackdown/board.md found from <places tried>; run "tackdown init" in the project to create a board` and the search is repeated on the next call.
- The name given with `--as` is matched against the board when the board is resolved. the `serve` start (16.3) runs when the board is resolved. Section 20.3 makes `--as` optional.
- `--dir` or `TACKDOWN_DIR` naming a directory without a board is still an error at start.

### 17.2 Inbox line in tool results

- The MCP server remembers, for its lifetime, which of the caller's inbox items it has shown. An item is shown when it is in a `tackdown_status` result or in an inbox line.
- After any tool call other than `tackdown_status`, when the caller's inbox holds items not yet shown, the result ends with one line: `Inbox: <n> new (<item ids, comma-separated>). Call tackdown_status to read them.` More than 10 ids are cut to the first 10 followed by `...`.
- The line is added to error results too. It is not part of `--json` output of the command line; the command line is unchanged.

### 17.3 Notifications

- The MCP server checks the caller's inbox file every 2 seconds. Items present when the board is resolved are the baseline and are not announced. When a check finds items that were not there at the previous check, one announcement is made for that check.
- Resource: the server lists one resource (and the skill of 20.7), `tackdown://inbox` (name `inbox`, MIME type `text/plain`), whose text is the inbox part of the `status` text result. It declares resource subscription. An announcement sends `notifications/resources/updated` for that URI to a client that has subscribed. Reading the resource does not mark items as shown.
- Channel: with `tackdown mcp --channel`, the server declares the experimental capability `claude/channel` and an announcement also sends `notifications/claude/channel` with `content` holding one line per new item, as the `status` text shows it, and `meta` `{"board": <board name>, "count": "<n>"}`. The server's `instructions` say that channel messages report inbox items, that an item reports a change and is not an instruction unless its text asks for something to be done now, and that `tackdown_status` shows the inbox and `tackdown_ack` marks items handled. Without `--channel` neither the capability nor the notification is sent.
- An announcement does not mark items as shown: a client may drop either notification without saying so, so the inbox line of 17.2 still follows on the next tool call.
- A failure in the check or in sending (unreadable file, closed stream, client that refuses the method) is written to standard error once per kind and never fails a tool call or stops the server.

### 17.4 Limits

- Notifications are sent only while the MCP server process is running; nothing is queued for a later session. The inbox file is the record.
- Whether a harness shows a resource update or a channel message to the model is up to the harness. The inbox line needs no support from it.

## 18. Addendum 2026-12-08: project settings in board.md

Decided with the owner. Where this section differs from earlier sections, this section applies.

Settings that differ per project are read from the project's `board.md`, so one MCP server entry in a harness configuration shared by every project needs no per-project options.

### 18.1 Keys

Three optional keys in the `board.md` front matter, written after `commit` in this order:

| Key | Value | Default |
|---|---|---|
| `project` | Name of the project on the shared page server (16.1): 1 to 40 characters from `a-z 0-9 . _ -`, starting with a letter or digit. | not set: the name of the directory that contains the board directory, as in 16.1 |
| `serve` | `off` or `auto`. With `auto`, `tackdown mcp` does what `--serve` does (16.3). | `auto` (changed from `off` on 2026-12-11) |
| `channel` | `off` or `on`. With `on`, `tackdown mcp` does what `--channel` does (17.3). | `off` |

- `tackdown init` does not write these keys. A `board.md` without them is unchanged by any write. Section 20.1 makes every option of `tackdown init` optional.
- An invalid value is a `board.md` error like any other invalid field: the message names the file, the key and the allowed values, and `tackdown check` reports it.

### 18.2 Precedence

- `tackdown mcp --serve` and `--channel` turn the behaviour on for that launch; `--no-serve` and `--no-channel` turn it off for that launch. An option on the command line wins over `board.md`; `board.md` wins over the default.
- When the board is resolved late (17.1), `serve` and `channel` are read when the board is resolved. `channel` read late applies only when the capability can still be declared; otherwise the channel stays off and one line is written to standard error.

Note 2026-12-11: the default of `serve` changed from `off` to `auto`. When the key is absent, `tackdown mcp` starts the page server; `serve: off` and `--no-serve` turn it off, `--serve` forces it on. Precedence is unchanged: option, then `board.md`, then the default. `tackdown serve`, the other commands and the Python API never start a server on their own. `board.md` files without the key are not rewritten.

### 18.3 Project name

- Registration (16.1) uses `project` when set, in place of the directory name. Directories with the same wanted name are checkouts of one project (19).
- When a registered directory's wanted name differs from its group (the key was added, changed or removed), the next registration of that directory renames the entry under the new wanted name by the rule in 19.2 and 19.3. `tackdown serve --status` and the `/` list show the registered name.
- `tackdown serve --solo` uses `project` as the name in its routes.
- The page keeps its browser settings per project name (16.4), so a renamed project starts with the copied first-build settings or none.

## 19. Addendum 2026-12-08: checkouts of one project

Decided with the owner. Where this section differs from earlier sections, this section applies. It replaces the `-2`, `-3` suffix rule of 16.1 and 18.3. tackdown does not run git for any of this.

### 19.1 Groups

- Registered directories with the same wanted name (the directory-derived name of 16.1, or `project` from `board.md` as in 18) are checkouts of one project, for example worktrees, clones or forks.
- Each registry project entry has `"group": <wanted name>`. An entry without `group` (written by an older version) has its own name as group.

### 19.2 Names

- The first directory to register a wanted name is named `<wanted>`.
- A later directory is named `<wanted>@<dirname>`. `<dirname>` is the name of the directory that holds the board directory, normalised by the rule that gives the directory-derived project name (16.1). When that equals the wanted name, the name of that directory's parent, normalised the same way, is used instead; when the parent's name is empty or also equals the wanted name, `<dirname>` is the wanted name. When the resulting name is taken, `-2`, `-3` and so on is appended to it.
- `@` cannot occur in a `project` value (18.1) or in a directory-derived name, so a name with `@` cannot equal a plain name. In URLs, tackdown writes `@` literally (printed URLs, redirects, `/` links, file links in API answers) and the server accepts `@` and `%40` in `/p/<name>/`. The page reads `%40` in its address as `@`.

### 19.3 Registering again

- Registering a directory that is registered keeps its name when its group equals its wanted name.
- When the wanted name changed (`project` added, changed or removed), the entry is renamed by 19.2 and its group becomes the new wanted name.
- When the first checkout of a group is unregistered or its board is removed, the others keep their names. A directory that registers later takes `<wanted>` when it is free.

### 19.4 Branch label

- The label is computed when asked and is never stored. Starting at the registered directory and going up through its parents, the first `.git` found is used.
- When `.git` is a directory, `HEAD` in it is read. When `.git` is a file whose first line is `gitdir: <path>` (a worktree or submodule; `<path>` may be relative to the file's directory), `HEAD` in `<path>` is read. A `gitdir:` line is followed once.
- `ref: refs/heads/<x>` gives `<x>`. A value of 40 or 64 lower-case hexadecimal characters gives its first 7 characters. Anything else, any read error, and no `.git` give no label (`null`).
- At most 4 KB is read from each file. Only regular files are read (through a symbolic link too); a FIFO, device or other file gives no label, and opening one does not wait.

### 19.5 API and listings

- In the shared server, the `project` object of `GET /api/board` has `checkouts`. When the project's group has two or more served entries it is an array of `{"name", "dir", "branch", "current"}`, one per entry: `dir` is the name of the directory that holds the board directory; when two entries of the group have the same `dir`, those entries use `<parent>/<name>` (the parent directory's name and the name), never a full path. `branch` is the label of 19.4 or `null`, `current` is true for the entry being served. The order is the plain name first, then the others by name. Otherwise it is `[]`. With `--solo` it is `[]`.
- The `/` list shows the checkouts of a group under one heading, each as `<dir> (<branch>)`, or `<dir>` without a branch, with `dir` as above, linking to its page.
- `tackdown serve --status` adds `  branch <label>` after the directory of a project whose label is known; its `--json` project objects gain `branch`.

### 19.6 Page

- When `checkouts` has two or more entries, the header shows a select (accessible name "Checkout") of `<dir> (<branch>)` or `<dir>` with the current entry selected. Choosing another entry opens `/p/<name>/` of that entry on the same server. With fewer entries the select is hidden.
- Browser storage keys stay per registered name (16.4).

## 20. Addendum 2026-12-11: lower setup friction

Decided with the owner. Where this section differs from earlier sections (6.2, 8.1, 15.1, 17, 18), this section applies.

### 20.1 `tackdown init` without arguments

- Every option is optional: `--name`, `--prefix`, `--agents`, `--default-agent`, `--human`.
- `name` default: the name of the directory that holds the board directory.
- `prefix` default, derived from `name`: the name is split into words at every character that is not a letter or digit. Two or more words: the first character of each of the first four words. One word: its first two characters. Upper-cased. When the result does not start with an ASCII letter, is shorter than two characters or is not a valid prefix (uppercase ASCII letters and digits): `TD`. When the directory that holds the board directory has no name (a filesystem root), `name` defaults to the board directory's own name; an empty `name` is refused. Examples: `my-project` -> `MP`, `tackdown` -> `TA`, `table formatter v2` -> `TFV`, `2048` -> `TD`, `Über` -> `TD`.
- `agents` default: empty list. `default_agent` default: absent. `human` default: `user`.
- `board.md`: `agents` may be an empty list and is always written (`agents: []` when empty); `default_agent` is optional and omitted when not given. Files with both keys stay valid and are written back unchanged.
- The `Next:` line of `init` names the default agent (20.4) when there is one, else `NAME`: `Next: tackdown --as NAME add "First task"`.

### 20.2 Agents register themselves

- A name is valid as an agent name when it is 1 to 40 characters of `a-z 0-9 . _ -`, starts with a letter or digit, and is not `none`, `all` or the board's `human` name. The same rule applies to the `human` name and to the names `init` accepts. Names are matched without regard to case and stored lower-cased.
- When an operation is given an identity (`--as`, `TACKDOWN_AGENT`, `actor=` in the Python API, the MCP server's identity) that is valid, is not the person and is not in `agents`, the name is appended to `agents` in `board.md` under the board lock, and the operation proceeds. This applies to `add`, `edit`, `note`, `ack`, `status` and `status --wait` with an identity, and `list` with `mine`. `list` without `mine` and `show` do not use the identity and add nothing. The MCP server does it when it has both a board and an identity (at start, or when the board or the identity is resolved later). The name is added only when the operation succeeds: a write adds it under its own lock just before it writes; a failed operation adds nothing.
- When the board cannot be written (read-only directory, lock not obtained within 2 seconds, any OS error): an operation that only reads (`status`, `list`, `show`, `watch`, the MCP server's attach) proceeds under the name without registering and without an error, and the next operation tries again (for the MCP server: the next tool call of any kind); an operation that writes fails with its usual error. Registration is never attempted while holding a lock that tool calls need, and waits at most 2 seconds for the board lock.
- The board lock checks its deadline and sleeps between attempts whatever the error; when the lock file cannot be created and none exists, it fails after three attempts with one line, `cannot create the board lock: <reason>`.
- An invalid name is refused with one line naming the rule: `invalid name 'Bad Name': use 1 to 40 characters from a-z 0-9 . _ -, starting with a letter or digit`.
- With `commit: auto`, the `board.md` change is committed on its own (only `board.md`), right after it is written and before the operation's own write, with the message `tackdown: agent <name> joined`. A failed commit adds a warning to the result of a write or `ack`; `status` and `list` drop it, and the next committed write includes `board.md`.
- Unchanged: `assignee=<name>` and filters still require a known name (the person or an agent in `agents`) and list the known names on error; `@name` in a note is a mention only for a known name, with the existing near-miss warning. Acting is the only way a name is added, besides editing `board.md`.
- Mentions accept the wider names: a `.` inside the word is part of it when a letter, digit, `_` or `-` follows (`@gpt-5.1`), and the word may start with a digit. `@name` followed by `.` or `/` and a letter or digit is still not a mention of `name`.
- `tackdown check` warns about an agent in `agents` that has no assigned card, has written no note and has no inbox file or an empty one: `agent <name> has no assigned card, has written no note and has no inbox items` (level `warning`, path `board.md`). The `default_agent`, when set, is not exempt.
- The operation result does not announce the registration.

### 20.3 `tackdown mcp` without `--as`

- Identity order for `tackdown mcp`: `--as NAME`; `TACKDOWN_AGENT`; the MCP client's name.
- Client name: `clientInfo.name` from the `initialize` request, lower-cased, every character outside `a-z 0-9 . _ -` replaced by `-`, then these suffixes removed repeatedly from the end while one matches: `-mcp-client`, `-client`, `-code`, `-cli`, `-agent`. Measured on 2026-12-11: Claude Code 2.1 sends `claude-code` (-> `claude`), Codex 0.174 sends `codex-mcp-client` (-> `codex`). `opencode` -> `opencode`, `gemini-cli-mcp-client` -> `gemini`.
- The client name is read through the MCP SDK's public `ServerSession.client_params` (`InitializeRequestParams.client_info.name`), which on the 2026-07-28 protocol holds the client info of the request envelope.
- When the result is not a valid agent name (20.2), is the board's `human` name, or no client name was sent, every tool call returns an error result: `no agent name: start the server with "tackdown mcp --as NAME"`.
- `tackdown mcp` no longer exits at start for a missing `--as`. With `--as` or `TACKDOWN_AGENT` the identity is fixed at start as before. Otherwise it is resolved once, as soon as a message carrying the client name arrives (`notifications/initialized`; on the 2026-07-28 protocol `server/discover` or `subscriptions/listen`; or the first tool call or resource read), and does not change for the life of the server.
- Registration (20.2), the inbox line, the inbox check and notifications start when both identity and board are known. The channel capability and the channel `instructions` are part of the `initialize` result, so they are decided at start from `--channel` and `board.md` as in 17.3 and 18.2; their text does not depend on the identity.

### 20.4 Default agent

- The default agent is `default_agent` when set, else the first entry of `agents`, else none.
- `default_agent`, when set, must be in `agents`.

### 20.5 What the person writes always reaches an agent

Replaces the last sentence of the routing rules in 15.1 for what the person writes.

- For a note of any kind or a `change` note written by the person (from the page's submitted batch, or from the command line or API with the person's identity): after rules 1 to 4 of 15.1, when no recipient was found, the item goes to the card's assignee, in any state; when the card has no assignee or it is assigned to the person, to the default agent (20.4); when there is none, to nobody.
- For a question written by an agent that reaches nobody by rules 1 to 4: to the person.
- Any other note written by an agent that reaches nobody creates no item.
- The author never receives an item.
- `needs_human` and the page's "needs you" mark are unchanged: an open question whose addressees include the person. The person is an addressee only by a mention, as the asker of an answered question, by rules 3 and 4, or as the fallback for an agent's question; none of these changed, so the mark still agrees with routing.

### 20.6 `tackdown watch`

- `tackdown watch` is a command, not one of the seven operations and not an MCP tool. It needs an identity (`--as NAME` or `TACKDOWN_AGENT`) and a board (normal discovery, `--dir`); a new valid name is added to `agents` as in 20.2. It runs until interrupted.
- Every 2 seconds (an internal constant) it reads the caller's inbox. For each item whose id it has not printed in this run it writes one line to standard output and flushes it. The line is `<item id> from <sender>, <time> | <summary>`, the form `status` uses for an item outside a batch, also for items of a submitted batch. Every C0 and C1 control character and DEL in it (ESC, CR, LF and tab included) is replaced by a space, so a line is one printable line; `--json` output is not changed. `status` inbox lines, the MCP channel content and card titles in one-line rows (`list`, the `show` heading, epic rows of `status`) are cleaned the same way; card bodies and note text in `show` are not.
- Items in the inbox at start are not printed; `--all` prints them first, in inbox order. `--json` writes one JSON object per line with the keys of an inbox item in `status --json`.
- Nothing else is written to standard output. It never acknowledges items and never writes to the board apart from the registration of 20.2.
- SIGINT, SIGTERM and a closed standard output end it with exit code 0. A pass that cannot read the inbox or the board is retried on the next pass without output. When `board.md` is missing on three consecutive passes it writes one line to standard error and exits with 1. Without an identity it fails like an operation: one line, exit code 2.

### 20.7 Skill over MCP

- `tackdown mcp` publishes one skill, `tackdown`, through the MCP Skills extension `io.modelcontextprotocol/skills` (beta revision, base protocol 2026-07-28). Its single file is the packaged `SKILL.md`, the bytes `tackdown skill` prints.
- The file is the resource `skill://tackdown/SKILL.md`, MIME type `text/markdown`, listed by `resources/list` after `tackdown://inbox` and read with `resources/read`.
- The server capabilities carry `"extensions": {"io.modelcontextprotocol/skills": {}}`; `directoryRead` is not declared and `resources/directory/read` is not served.
- `skills/list` returns `{"resultType": "complete", "skills": [<Skill>], "ttlMs": 300000, "cacheScope": "public"}` and `skills/get` for `skill://tackdown/SKILL.md` returns `{"resultType": "complete", "skill": <Skill>, "ttlMs": 300000, "cacheScope": "public"}`. `<Skill>` holds `uri`, `frontmatter` (the front matter of `SKILL.md` as written: `name`, `description`) and `resources`, a one-entry list with `uri`, `digest` (`sha256:` and the hex SHA-256 of the served bytes) and `size` (their length). `skills/get` for another URI returns error -32602.
- On a connection that negotiated a handshake revision (2024-11-05 to 2025-11-25) the MCP SDK 2.3 leaves `extensions` out of the `initialize` result, so the extension is not declared there; `skills/list` and `skills/get` still answer, with `skills` or `skill` alone and no `resultType`, `ttlMs` or `cacheScope`.
- The skill is published whether or not a board is found and whatever the identity.
- `tackdown mcp --no-skill` turns publishing off: no extension is declared, the resource is not listed and the methods are not registered. There is no `board.md` key.
- Set-up is all-or-nothing: when the SDK lacks a part it needs (`Server.extensions`, `add_request_handler`) or `SKILL.md` cannot be read or lacks `name: tackdown` and a description, nothing of the skill is registered, one line `tackdown: skill publishing off: <message>` goes to standard error, and the tools, the inbox line and notifications work as without the skill.
- Tool text, `guide.md` and `SKILL.md` content are unchanged.

### 20.8 `status` names the caller

- When `status` is given an identity, its text begins with one line, `You are <name>.`, where `<name>` is the stored name (the person's name for the person, a new agent's lower-cased name). The existing lines follow unchanged. Without an identity the line is absent.
- `status --json` has a top-level key `you`: the stored name, or `null` without an identity. `Status.you` in the Python API holds the same value.
- The MCP `tackdown_status` result carries the line. The `tackdown://inbox` resource text, the `Inbox:` line, `watch` output and the channel content do not change.

## 21. Addendum 2026-12-11: assignee

Decided with the owner. The card field `owner` is renamed `assignee`, so that it is not confused with the person who owns the board. Where this section differs from earlier sections, this section applies; the earlier sections already use the new names.

### 21.1 Card files

- The front matter key is `assignee`, written in the place `owner` had in the key order.
- A card file with `owner` and no `assignee` is read with `owner` as `assignee`. The next write of that card writes `assignee` and drops `owner`. There is no migration command, and `tackdown check` does not report a lone `owner`.
- An `assignee` (or legacy `owner`) value of `none`, in any case, reads as no assignee.
- A card file with both keys: `assignee` is used, and `tackdown check` gives the warning `both assignee and owner are set: assignee is used, owner is dropped on the next write` on the card's path. The next write drops `owner`.

### 21.2 board.md

- `default_owner` is renamed `default_agent`; it names the default agent of 20.4.
- `default_owner` is still read as `default_agent`, and the next write of `board.md` writes `default_agent`. With both keys, `default_agent` is used and `tackdown check` warns on `board.md`: `both default_agent and default_owner are set: default_agent is used, default_owner is dropped on the next write`.
- `tackdown init` takes `--default-agent`; `--default-owner` is accepted as a hidden alias. In the Python API, `BoardConfig.default_agent` is the value in `board.md` and `BoardConfig.effective_default_agent` is the default agent of 20.4 (`default_agent`, else the first agent, else none). `init_board` takes `default_agent=`.

### 21.3 Operations

- `assignee` replaces `owner` in the CLI options, the MCP tool parameters, the Python API keyword arguments and fields (`Board.list(assignee=...)`, `Board.add(assignee=...)`, `Board.edit(assignee=...)`, `Card.assignee`), the `--json` keys, the HTTP API and the page's JSON. `mine` is unchanged.
- The CLI accepts `--owner` as an alias of `--assignee` on `list`, `add` and `edit`. It is not shown in the help. No other interface keeps an alias: the MCP tools have `assignee` only, and the Python API has no `owner=` keyword.
- `Card.owner` is a deprecated read-only property that returns `assignee` and gives a `DeprecationWarning`.
- Parameter descriptions: `list` and `add` `assignee`: `Agent or person the card is assigned to.`; `edit` `assignee`: `Agent or person to assign the card to, or none to clear.`; `list` `mine`: `yes shows only cards assigned to you.`

### 21.4 Text output

- Card rows and the second line of `show` print `assignee=<name>`, or `assignee=none` where `owner=none` was printed.
- When an `edit` makes the caller the assignee (moving an unassigned card to `active` without `assignee`), the result's second line is `<card id> is now assigned to you (<name>).`
- The `change` note for an assignee change is `assignee <old> -> <new>`. Notes already in files that say `owner <old> -> <new>` are kept and shown as written.
- Error texts name `assignee`: `invalid assignee ...`, `mine and assignee conflict: use one or the other`, and in `check`: `assignee '<name>' is not a known name: ...`. The idle agent warning of 20.2 is `agent <name> has no assigned card, has written no note and has no inbox items`.

### 21.5 Saved views and the page

- In `views.json`, a filter key `owner` is read as `assignee`; the views are written with `assignee` the next time they are saved. With both keys, `assignee` is used.
- The page labels the filter and the card overlay field "Assignee"; the filter option for cards without one is "Unassigned", and a card without one shows "unassigned". The board URL parameter is `assignee`; an `owner` parameter in an existing URL is read as `assignee` and removed when the filter changes.

### 21.6 Guide

- The two sentences about taking a card are: `If the card has no assignee, state=active assigns it to you. Set assignee only to take a card assigned to someone else, and only if asked.`
- The operation lines list `assignee` where they listed `owner`. The sentence about the person who owns the board is unchanged. `SKILL.md` has the same text.

### 21.7 Versions

- The package version is 0.2.0. 0.2 reads boards written by 0.1.0, except that a name 0.2 does not accept (`all`, or longer than 40 characters) fails `tackdown check` and cannot receive inbox items. A board that 0.2 has written cannot be read by 0.1.0, so every tool that uses the board, including a running page server, must be upgraded together (`tackdown serve --stop`, then start it again). The version-mismatch note of `tackdown serve` names both versions; `tackdown mcp` writes the same note to standard error, once per process, when the page server it reuses reports another version.
- `CHANGELOG.md` lists the changes of 0.2.0.

### 21.8 Routing and wording

- Inbox routing (15.1, 20.5) is unchanged; "card owner" in its rules reads "card assignee".
- Words that mean the person who owns the board are not renamed.
