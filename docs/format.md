# tackdown file format

This document specifies the files in a tackdown board directory. The tool reads and writes these files; the files are the source of truth.

Each example below is preceded by a line `Example: <path>`. The tests parse every such example with the parser for that path.

## 1. Directory layout

```
tackdown/
  board.md              board settings and headline summary
  milestones/M1.md      one file per milestone, named <id>.md
  cards/TD-17.md        one file per card, named <id>.md
  inbox/alpha.md      unhandled items for one recipient, named <name>.md
  views.json            saved views of the web page, optional
  .gitignore            contains .lock*, .draft.json and *.tmp-*
  .lock                 write lock, not committed
  .lock.takeover        guard used while replacing a stale lock, not committed
  .draft.json           the person's unsubmitted queue, not committed
```

- The directory is named `tackdown/` by default. Discovery accepts any directory that contains `board.md`.
- `inbox/<name>.md` is created on first use and may be empty. Names are lowercase.
- Files are UTF-8 with `\n` line endings. The reader also accepts `\r\n` and a bare `\r` (see 5.3).
- Writes go to a temporary file in the same directory and are moved into place with `os.replace`.
- Timestamps are UTC, format `YYYY-MM-DDTHH:MM:SSZ`.

## 2. Front matter subset

`board.md`, milestone files and card files start with a front matter block:

- The first line is `---`. The block ends at the next line that is exactly `---`.
- Each line between them is `key: value`. Blank lines and comments are not allowed.
- Keys are lowercase letters and `_`, starting with a letter. A repeated key is an error.
- A value is one of:
  - a plain scalar: the text after `: `, with surrounding whitespace removed;
  - a double-quoted string with JSON escapes (`\"`, `\\`, `\n`, `\uXXXX`);
  - an inline list `[a, b, c]` of items made of letters, digits, `_`, `.`, `+`, `-`, starting with a letter, digit or `_`. `[]` is an empty list. Items of the card key `links` may also contain `~ / % : ? # @ ! $ & ' ( ) * ; =` and start with any allowed character; no item may contain a space, comma, bracket, quote or backslash.
- No nesting, no multi-line values, no anchors.
- A key with an empty value is read as not set.
- Unknown keys are accepted, kept, and written back after the known keys in alphabetical order.
- An error names the file and the line.

The writer:

- emits known keys in the fixed order given for each file below;
- omits keys that are not set or are empty, except `agents` in `board.md`, which is written as `agents: []` when empty;
- always double-quotes `title` (card and milestone) and `name` (board);
- writes other values as plain scalars when they consist of letters, digits, and `_ . : / + -` and spaces, start with a letter, digit or `_`, contain no `: `, and do not end with a space; otherwise it double-quotes them with JSON escapes (non-ASCII characters are kept as they are).

## 3. board.md

Keys, in write order:

| Key | Value | Required |
|---|---|---|
| `name` | Board name. | yes |
| `prefix` | Default card id prefix: uppercase letters and digits, starting with a letter. | yes |
| `human` | Name of the person, addressed as `@name`. | yes |
| `agents` | List of agent names. An agent that acts under a name not in the list is appended to it. | no (empty list) |
| `default_agent` | The default agent: receives what the person writes on a card without an assignee, when nobody else is addressed (section 7). Must be in `agents`. | no; default: the first entry of `agents` |
| `commit` | `off` or `auto`. | no, default `off` |
| `project` | Name of the project on the shared page server: 1 to 40 characters from `a-z 0-9 . _ -`, starting with a letter or digit. | no; default: the name of the directory that holds the board directory |
| `serve` | `off` or `auto`. With `auto`, or when the key is absent, `tackdown mcp` starts the page server as `--serve` does. With `off` it does not. | no, default `auto` |
| `channel` | `off` or `on`. With `on`, `tackdown mcp` sends channel notifications as `--channel` does. | no, default `off` |

Names are 1 to 40 characters from `a-z 0-9 . _ -`, starting with a letter or digit, and unique across `human` and `agents`. `none` is not a valid name, milestone id or label, because `edit` reads it as "clear"; `all` is not a valid name, because `ack` reads it as every item.

The default agent is `default_agent` when set, else the first entry of `agents`, else none. `tackdown init` writes `agents` always and `default_agent` only when it is given; a `board.md` that has both keys is written back unchanged. Older files have `default_owner` in place of `default_agent`; it is read as `default_agent` and written as `default_agent` on the next write of `board.md`. When both are present, `default_agent` is used and `tackdown check` warns. 0.2 reads boards written by 0.1.0, except that a name 0.2 does not accept (`all`, or longer than 40 characters) fails `tackdown check` and cannot receive inbox items. A board that 0.2 has written cannot be read by 0.1.0, so every tool that uses the board, including a running page server, must be upgraded together (`tackdown serve --stop`, then start it again). `tackdown check` warns about an agent that has no assigned card, has written no note and has no inbox items.

`tackdown init` does not write `project`, `serve` or `channel`, and a write never adds them: a `board.md` without them stays byte-for-byte the same. An invalid value is a `board.md` error, for example `board.md: invalid serve 'on': use off, auto`; every command that reads the board, `tackdown check` included, reports it. On `tackdown mcp`, `--serve`/`--no-serve` and `--channel`/`--no-channel` override `serve` and `channel` for that launch. A registered project whose name is `<project>-<n>` because the name was taken keeps that name; it is not renamed when `<project>` becomes free. Versions of tackdown without these keys read a `board.md` that has them without error and ignore them, and when they write `board.md` they keep them but write them in alphabetical order (`channel`, `project`, `serve`) after `commit`, mixed with any other unknown keys.

The text after the front matter is the headline shown at the top of the page and in `status`. It is free text and may be empty.

Example: board.md

```
---
name: "Demo"
prefix: TD
human: user
agents: [claude, alpha, beta]
default_agent: claude
commit: off
---
Readiness: M1 in progress. Blockers: none.
```

The example has none of the optional keys `project`, `serve`, `channel`. With them, they follow `commit` in this order:

```
commit: off
project: demo-site
serve: auto
channel: on
```

## 4. Milestone file

`milestones/<id>.md`. Milestone ids are letters, digits, `.`, `_`, `-`, starting with a letter or digit.

| Key | Value | Required |
|---|---|---|
| `id` | Milestone id. | yes |
| `title` | Title. | yes |
| `state` | `planned`, `active`, `released`. | yes |
| `order` | Integer. The roadmap sorts by it. | yes |

The text after the front matter is an optional description.

Example: milestones/M1.md

```
---
id: M1
title: "M1: first release"
state: active
order: 20
---
Command line, config file and installer.
```

## 5. Card file

`cards/<id>.md`. Card ids are `PREFIX-N`: an uppercase prefix (letters and digits, starting with a letter), `-`, and a positive integer. N counts up per prefix.

| Key | Value | Required |
|---|---|---|
| `id` | Card id. | yes |
| `title` | One-line title. | yes |
| `type` | `epic`, `feature`, `bug`, `task`. | yes |
| `state` | `todo`, `active`, `blocked`, `verify`, `done`. | yes |
| `priority` | `low`, `normal`, `high`, `urgent`. | no, default `normal` |
| `assignee` | The human or an agent name. | no |
| `milestone` | Id of an existing milestone. | no |
| `parent` | Id of a card of type `epic`. Not allowed on an epic. | no |
| `labels` | List of short lowercase words. | no |
| `links` | List of paths relative to the repository root and `http://` or `https://` URLs (see 5.4). | no |
| `created` | UTC timestamp. | written by the tool |
| `updated` | UTC timestamp, set on every write. | written by the tool |

Key write order: `id`, `title`, `type`, `state`, `priority`, `assignee`, `milestone`, `parent`, `labels`, `links`, `created`, `updated`, then unknown keys.

Older card files have `owner` in place of `assignee`. `owner` is read as `assignee`, and the next write of the card writes `assignee` and drops `owner`. When a file has both keys, `assignee` is used and `tackdown check` warns; a lone `owner` is not reported. A value of `none` (in any case) reads as no assignee.

### 5.1 Sections

The text after the front matter has up to three parts, in this order:

1. Description: everything before the first `## Next` or `## Notes` line. The first paragraph is the summary shown on the expanded card.
2. `## Next`: optional. One or two lines naming the next step. It ends at `## Notes` or the end of the file.
3. `## Notes`: optional. Append-only. Everything after the `## Notes` line belongs to the notes.

A `## Next` line after `## Notes` is note text. Leading and trailing blank lines of each section are removed.

### 5.2 Note heading

Each note starts with a line:

```
### n<seq> <timestamp> <author> <kind> [<ref>]
```

- `n<seq>`: `n` and an integer, unique in the card, increasing.
- `<timestamp>`: UTC timestamp.
- `<author>`: the human or an agent name, without spaces.
- `<kind>`: `note`, `question`, `answer` or `change`.
- `<ref>`: the note id of the question being answered. Writers emit it only on `answer` notes; the reader accepts it on any kind.

The note text follows until the next note heading. Any line in the notes that starts with `###` must be a valid note heading. Non-blank text between `## Notes` and the first heading is an error.

`change` notes are written by the tool: for a priority change in a submitted batch (`priority normal -> high`), for an assignee change by `edit` (`assignee alpha -> beta`), and for a state change by `edit` made by someone other than the card's assignee on a card that has an assignee (`state active -> verify`). The assignee changing the state of a card assigned to them, or a state change on an unassigned card, writes no note.

### 5.3 Text escaping

Line endings are LF. A CRLF or a bare CR in any text the tool is given (description, `Next`, note text, milestone description) is stored as LF, and a file is read with CRLF and bare CR taken as LF. Titles are one line: runs of whitespace, including line breaks, become one space.

In description, `Next` and note text, a line that starts with `#`, or that is exactly `---`, is stored with one leading backslash so it cannot be read as a section heading, a note heading or the end of front matter. A line that already starts with backslashes followed by `#` or `---` gets one more. On reading, one backslash is removed from every line of that form.

Example: cards/TD-17.md

```
---
id: TD-17
title: "Validate the config file on load"
type: bug
state: verify
priority: high
assignee: alpha
milestone: M1
parent: TD-3
labels: [config, cli]
links: [docs/config-errors.md, https://example.org/config-spec]
created: 2026-12-06T14:00:00Z
updated: 2026-12-06T15:10:00Z
---
Description in Markdown. The first paragraph is the summary shown on the
expanded card.

\# This line starts with a hash and is stored with a backslash.

## Next

Confirm the error messages with beta.

## Notes

### n1 2026-12-06T14:02:00Z alpha question
Should an unknown key be an error?

### n2 2026-12-06T15:10:00Z user answer n1
No, a warning. @beta please confirm.

### n3 2026-12-06T15:10:00Z user change
priority normal -> high
```

### 5.4 Links

`links` lists files and pages that belong to the card. Each entry is one of:

- an `http://` or `https://` URL with a host;
- a path relative to the repository root. The repository root is the nearest directory at or above the board directory that holds `.git` (a directory or a file, so worktrees and submodules count), or the board directory's parent when there is none.

A path may not be absolute, start with `~`, have a first segment containing `:` (another scheme or a drive letter), contain an empty, `.` or `..` segment, or have a `.git` segment (any case). Entries are ASCII and use only the characters of the `links` list grammar in section 2. `add` and `edit` refuse an invalid entry and drop repeats; a path that does not exist is written and reported as a warning. A card file with an invalid entry (for example a hand-written quoted value with a space or line break) cannot be read: the error names the file and the line of the `links` key, like any other invalid field, and `tackdown check` reports it. `tackdown check` reports a missing path as a warning.

In a `links` entry `%` is an ordinary character: `docs/100%25.md` names a file called `100%25.md`. Markdown link targets in card text (below) are %-decoded: `[x](docs/a%20b.md)` names `docs/a b.md`.

The web server sends a file at `GET /p/<name>/files/<path>` (`<name>` is the project name, docs/api.md 2.13) only when `<path>` is in some card's `links` or is the target of a relative Markdown link (`[text](path)` or `![alt](path)`, outside code) in some card's description, `Next` or notes. A Markdown target has its query and fragment removed and its `%` escapes decoded, and must meet the path rules above, except that it may contain spaces. See docs/api.md section 2 for the response rules.

## 6. Inbox file

`inbox/<name>.md` has no front matter. It holds the unhandled items for one recipient, one line each:

```
- <card-id>#<note-id> <timestamp> <sender> <batch> <summary>
```

- `<card-id>#<note-id>`: the item id. Every item points at one note; no counter is stored.
- `<sender>`: the name that wrote the note, without spaces.
- `<batch>`: `batch` for items from one Submit, otherwise `-`. Items from one Submit share sender and timestamp.
- `<summary>`: the rest of the line, one line.

`ack` deletes the lines. Blank lines are ignored. Any other line that does not match is an error.

Example: inbox/alpha.md

```
- TD-17#n2 2026-12-06T15:10:00Z user - answer: No, a warning. @beta please confirm.
- TD-17#n3 2026-12-06T15:10:00Z user batch change: priority normal -> high
```

A note, an edit or a submitted action creates an item for each of its addressees (see Addressees in section 7). An edit that writes no note (for example the assignee moving a card assigned to them without `note`) creates no item. Answering a question removes the matching item from the answerer's inbox.

## 6a. views.json

`views.json` holds the saved views of the web page. Agents and operations do not use it. It is optional; a missing file means no views. It is written by `PUT /api/views` (docs/api.md 2.11) as a whole, under the board lock and atomically, and is committed with `commit: auto`.

The file is a JSON list of at most 50 objects, each with exactly two keys:

- `name`: a string of 1 to 40 characters after runs of spaces are collapsed to one space and leading and trailing space removed. Control characters (line breaks and tabs included), U+2028 and U+2029 are refused. Names are unique, compared exactly.
- `filters`: an object whose keys are any of `milestone`, `type`, `assignee`, `label`, `text`, `epic`, `group`. An `owner` key (the former name of `assignee`) is read as `assignee`, and the views are written with `assignee` the next time they are saved; with both keys, `assignee` is used. Every value is a string of at most 200 characters without control characters, U+2028 or U+2029. `type` is a card type or `""`; `group` is `none`, `epic`, `milestone` or `""`. The other values are not checked against the board, so a view that names a deleted milestone stays valid. Any other key is an error.

`tackdown check` reports invalid JSON or an invalid entry as an error on `views.json`.

Example:

```
[
  {"name": "Release 5 bugs", "filters": {"milestone": "M5", "type": "bug", "group": "epic"}},
  {"name": "Exporter work", "filters": {"epic": "TD-1", "assignee": "alpha", "text": "csv"}}
]
```

## 7. Derived values

These are computed on read and never stored.

- Open question: a note of kind `question` that no `answer` note references.
- Mention: `@name` where `name` is the human or a listed agent, compared case-insensitively. The `@` must be at the start of a line or follow whitespace or an opening bracket (`(`, `[`, `{`). Text inside code spans and fenced code blocks is not scanned. A `.` inside the word is part of it when a letter, digit, `_` or `-` follows (`@gpt-5.1`); `@name` followed by `.` or `/` and a letter or digit (for example `@name.txt`, `@a/b`) is not a mention of `name`. Any other `@word` is plain text and is never refused. When an `@word` of four or more characters is within two edits of a known name, the operation succeeds and its output carries a warning: `@alpah is not a known name; did you mean @alpha?`
- Addressees of a note: the names that get an inbox item for it. They are, in this order and without repeats:
  1. every mention in its text;
  2. the author of the question, when the note is an answer;
  3. for every note written by an `edit` that changes the assignee: the new assignee, and the previous assignee when the card was `active` before the edit;
  4. the card's assignee after the write, when the card is `active` before or after the write. A `note`, an answer or a submitted action does not change the state, so this is the card's current state.

  Every item points at a note. An `edit` writes notes only for an assignee change, for a state change by someone other than the card's assignee (see 5.2), and for its `note` argument; an edit that writes no note creates no item. Mentions notify only in notes: an `@name` in a card's description or `Next` notifies nobody and gives no near-miss warning. The note's author is never an addressee. A note of any kind, or a `change` note, written by the human (on the page or with the human's identity) that has no addressee by rules 1 to 4 is addressed to the card's assignee in any state, or to the default agent (section 3) when the card has no assignee or it is assigned to the human; with no default agent it has no addressee. A question an agent wrote with no addressee by rules 1 to 4 is addressed to the human. Any other note with no addressee creates no item; it is on the card.
- Needs you: a card with an open question whose addressees include the human, computed with the card's current state and assignee, not those at the time of the question. So it can differ from where the question's inbox item went, in both directions: a question sent to the human because the card was not active stops making the card need the human once the card is `active` with an assignee other than the asker (the human's item stays); a question sent to the assignee of an `active` card makes the card need the human once the card leaves `active` (the human has no item for it). A question the human wrote never makes a card need the human.
- Milestone progress: the non-epic cards whose own `milestone` is the milestone, counted by state. Percentage = done / total, rounded to a whole number; 0 when there are no cards.
- Epic progress: the same count over the epic's children. A child may belong to a different milestone than its epic. An epic is listed under its own milestone.
- Epics are left out of board columns, `status` counts, progress totals and `list`, unless `type=epic` is asked for. An epic's `state` is set by hand. `tackdown check` warns when an epic is `done` and has children that are not.

## 8. What is committed

With `commit: auto`, after each write operation or submitted batch, tackdown commits only these paths under the board directory: `board.md`, `.gitignore`, `views.json`, `cards/`, `milestones/`, `inbox/`. Other staged or unstaged changes in the repository are not included.

Not committed: `.lock`, `.lock.takeover`, `.draft.json` and temporary files named `<file>.tmp-<pid>`. `.gitignore` lists `.lock*`, `.draft.json` and `*.tmp-*`. `tackdown check` warns when an existing `.gitignore` lacks one of these lines.

tackdown never pushes, pulls or changes branches.
