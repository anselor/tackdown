# tackdown API reference

This document specifies the machine-readable interfaces: the JSON printed by `--json`, the HTTP API behind the web page, and the Python API. For the files on disk see `docs/format.md`.

Every JSON example below was produced by running the real command or request on a scratch board (project `Demo`, prefix `TD`, agents `alpha` and `beta`, person `user`). Times and the board version hash differ on every run.

## 1. JSON output

`--json` prints the result of a command as one JSON document, indented by 2 spaces. It applies to the seven operations, `check`, `init`, `milestone add|edit` and the forms of `serve` that do not run a server in the foreground. Without `--json` the same data is printed as plain text.

- Errors are not JSON. An error prints `error: <message>` on stderr, prints nothing on stdout and exits with the code in the table.
- The MCP tools `tackdown_status`, `tackdown_list`, `tackdown_show`, `tackdown_add`, `tackdown_edit`, `tackdown_note` and `tackdown_ack` return the plain text form, not JSON. The result has the error flag set when the call failed; its text is the one-line error message.
- Every key listed is always present. A value that is not set is `null`, or `""` or `[]` where stated.

| Exit code | Meaning |
|---|---|
| 0 | Success. `check` also exits 0 when it found only warnings. |
| 1 | Board error (`BoardError`), file error, or `check` found an `error` level problem. |
| 2 | Bad request (`BadRequest`, `NotFound`): invalid argument, unknown card, nothing to change. |

### 1.1 Shared objects

**Card** (`Card` in `model.py`):

| Key | Type | Meaning |
|---|---|---|
| `id` | string | Card id, like `TD-17`. |
| `title` | string | One line. |
| `type` | string | `epic`, `feature`, `bug` or `task`. |
| `state` | string | `todo`, `active`, `blocked`, `verify` or `done`. |
| `priority` | string | `low`, `normal`, `high` or `urgent`. |
| `assignee` | string or null | Person or agent name. |
| `milestone` | string or null | Milestone id. |
| `parent` | string or null | Id of the epic that holds this card. |
| `labels` | array of string | Labels in file order. |
| `links` | array of string | Repository paths and `http(s)` URLs in file order (docs/format.md 5.4). |
| `created` | string | UTC time, `YYYY-MM-DDTHH:MM:SSZ`. |
| `updated` | string | UTC time of the last change. |
| `body` | string | Description, may be multi-line. |
| `next` | string | What to do next; `""` when not set. |
| `notes` | array of Note | Oldest first. |
| `extra` | object | Front matter keys the tool does not know, kept as read. |

**Note**:

| Key | Type | Meaning |
|---|---|---|
| `id` | string | Note id, like `n3`, unique within the card. |
| `time` | string | UTC time. |
| `author` | string | Name of the writer. |
| `kind` | string | `note`, `question`, `answer` or `change`. |
| `ref` | string or null | For an answer, the id of the question it answers. |
| `text` | string | Note text. |

**Milestone**:

| Key | Type | Meaning |
|---|---|---|
| `id` | string | Milestone id, like `M1`. |
| `title` | string | Title. |
| `state` | string | `planned`, `active` or `released`. |
| `order` | integer | Sort position, ascending. |
| `body` | string | Description. |
| `extra` | object | Unknown front matter keys. |

**Progress**:

| Key | Type | Meaning |
|---|---|---|
| `counts` | object | Number of cards per state. All five states are always present. |
| `total` | integer | Sum of `counts`. |
| `percent` | integer | Share of `done` cards in `total`, rounded; `0` when `total` is 0. |

Progress counts never include epics.

**Inbox item**:

| Key | Type | Meaning |
|---|---|---|
| `id` | string | `<card id>#<note id>`, like `TD-2#n1`. |
| `time` | string | UTC time of the note. |
| `sender` | string | Author of the note. |
| `batch` | boolean | `true` when the item came from a submitted batch of the person's queue. |
| `summary` | string | `<kind>: <first line of the note, at most 100 characters>`. |

**Result envelope**, used by `add`, `edit`, `note` and `show`:

| Key | Type | Meaning |
|---|---|---|
| `card` | Card | The card after the change. |
| `warnings` | array of string | Messages that do not fail the command; see below. Always `[]` for `show`. |

Warnings are one of:

- `@word is not a known name; did you mean @name?`: a word starting with `@` in the body, next text or note is within edit distance 2 of a known name. Only words of 4 or more characters are checked.
- `board change was written but not committed: <reason>`: `commit: auto` is set in `board.md` and the git commit failed. The change itself is written.

The result of `add`, `edit` and `note` carries no separate key for the note that was added. It is the last element of `card.notes`.

### 1.2 `status`

Command: `tackdown --as NAME status --json`. `--as` is optional.

| Key | Type | Meaning |
|---|---|---|
| `you` | string or null | The stored name of the `--as` identity (the person's name for the person). `null` when no identity was given. The text output then begins with `You are <name>.` |
| `summary` | string | Board summary from `board.md`; `""` when not set. |
| `counts` | object | Cards per state, epics excluded. All five states are present. |
| `milestones` | array | One entry per milestone, sorted by `order` then `id`. |
| `milestones[].milestone` | Milestone | The milestone. |
| `milestones[].progress` | Progress | Cards with this milestone, epics excluded. |
| `milestones[].epics` | array | One `[Card, Progress]` pair per epic in the milestone. The progress covers the epic's children. |
| `no_milestone` | array | The same `[Card, Progress]` pairs for epics that have no milestone. `[]` when none. |
| `inbox` | array of Inbox item, or null | Unhandled items for the `--as` name. `null` when no identity was given. |
| `problems` | array of string | Files that could not be read, one message each, like `cards/TD-9.md:1: front matter is not closed by a '---' line`. `[]` when none. |

Example:

```
{
  "you": "user",
  "summary": "",
  "counts": {
    "todo": 1,
    "active": 0,
    "blocked": 0,
    "verify": 0,
    "done": 0
  },
  "milestones": [
    {
      "milestone": {
        "id": "M1",
        "title": "First release",
        "state": "planned",
        "order": 10,
        "body": "",
        "extra": {}
      },
      "progress": {
        "counts": {
          "todo": 1,
          "active": 0,
          "blocked": 0,
          "verify": 0,
          "done": 0
        },
        "total": 1,
        "percent": 0
      },
      "epics": [
        [
          {
            "id": "TD-1",
            "title": "Core epic",
            "type": "epic",
            "state": "todo",
            "priority": "normal",
            "assignee": null,
            "milestone": "M1",
            "parent": null,
            "labels": [],
            "links": [],
            "created": "2026-12-07T16:05:35Z",
            "updated": "2026-12-07T16:05:35Z",
            "body": "",
            "next": "",
            "notes": [],
            "extra": {}
          },
          {
            "counts": {
              "todo": 1,
              "active": 0,
              "blocked": 0,
              "verify": 0,
              "done": 0
            },
            "total": 1,
            "percent": 0
          }
        ]
      ]
    }
  ],
  "no_milestone": [],
  "inbox": [
    {
      "id": "TD-2#n1",
      "time": "2026-12-07T16:05:35Z",
      "sender": "alpha",
      "batch": false,
      "summary": "question: Which format? @user"
    }
  ],
  "problems": []
}
```

### 1.3 `list`

Command: `tackdown list --json [--state S] [--type T] [--assignee N] [--milestone M] [--parent ID] [--label L] [--mine yes] [--offset N] [--count N]`.

Done cards and epics are left out unless `--state` or `--type` asks for them. Cards are sorted by priority (urgent first), then prefix, then number. `--mine yes` needs `--as`.

| Key | Type | Meaning |
|---|---|---|
| `cards` | array of Card | The page, with notes. |
| `total` | integer | Number of cards that match, over all pages. |
| `offset` | integer | Number of cards skipped. |
| `problems` | array of string | Card files that could not be read, one message each. `[]` when none. Unreadable cards are not in `cards` or `total`. |

Example (the card is shortened to `{...}`):

```
{
  "cards": [
    {...}
  ],
  "total": 1,
  "offset": 0,
  "problems": []
}
```

The `{...}` stands for the Card object shown in 1.4.

### 1.4 `show`

Command: `tackdown show TD-2 --json`. The result envelope; `warnings` is always `[]`.

```
{
  "card": {
    "id": "TD-2",
    "title": "Parse input",
    "type": "task",
    "state": "todo",
    "priority": "normal",
    "assignee": "beta",
    "milestone": "M1",
    "parent": "TD-1",
    "labels": [],
    "links": [],
    "created": "2026-12-07T16:05:35Z",
    "updated": "2026-12-07T16:05:35Z",
    "body": "",
    "next": "",
    "notes": [
      {
        "id": "n1",
        "time": "2026-12-07T16:05:35Z",
        "author": "alpha",
        "kind": "question",
        "ref": null,
        "text": "Which format? @user"
      }
    ],
    "extra": {}
  },
  "warnings": []
}
```

`--all` has no effect on the JSON: all notes are always included.

### 1.5 `add`

Command: `tackdown --as alpha add "Parse input" --json`. Needs `--as`. The result envelope with the new card; its `id` is the new id. `--links docs/input-format.md,https://example.org/spec` sets `links`; `warnings` names each link path that does not exist (`link docs/input-format.md does not exist in the repository`). An invalid link is refused with exit code 2, for example `error: invalid link '../notes.md': a path may not contain a '..' segment`.

```
{
  "card": {...},
  "warnings": []
}
```

### 1.6 `edit`

Command: `tackdown --as alpha edit TD-2 --state active --note started --json`. Needs `--as`. The result envelope with the card after the change. When `--note` was given, the note is the last element of `card.notes`. A change of assignee appends a note of kind `change`, and so does a state change made by someone other than the card's assignee (`state active -> verify`). Near-miss `@name` warnings are given for `--note` only; mentions in `--body` and `--next` notify nobody. `--links` replaces the whole list (`none` clears it), with the warnings and errors of `add`.

```
{
  "card": {...},
  "warnings": ["@alpa is not a known name; did you mean @alpha?"]
}
```

### 1.7 `note`

Command: `tackdown --as alpha note TD-2 hi --json`. Needs `--as`. The result envelope; the new note is the last element of `card.notes`.

```
{
  "card": {
    "id": "TD-2",
    "title": "Parse input",
    "type": "task",
    "state": "todo",
    "priority": "normal",
    "assignee": "beta",
    "milestone": "M1",
    "parent": "TD-1",
    "labels": [],
    "links": [],
    "created": "2026-12-07T16:05:35Z",
    "updated": "2026-12-07T16:05:35Z",
    "body": "",
    "next": "",
    "notes": [
      {
        "id": "n1",
        "time": "2026-12-07T16:05:35Z",
        "author": "alpha",
        "kind": "question",
        "ref": null,
        "text": "Which format? @user"
      },
      {
        "id": "n2",
        "time": "2026-12-07T16:05:35Z",
        "author": "alpha",
        "kind": "note",
        "ref": null,
        "text": "hi"
      }
    ],
    "extra": {}
  },
  "warnings": []
}
```

### 1.8 `ack`

Command: `tackdown --as user ack all --json`, or `ack TD-2#n1,TD-2#n9`. Needs `--as`.

| Key | Type | Meaning |
|---|---|---|
| `removed` | array of string | Item ids that were in the inbox and are now removed. |
| `missing` | array of string | Item ids that were not in the inbox. Not an error. |
| `warnings` | array of string | Present only when there is a warning (a failed git commit). |

```
{
  "removed": [
    "TD-2#n1"
  ],
  "missing": []
}
```

### 1.9 `check`

Command: `tackdown check --json`. The JSON is an array, one object per problem; `[]` when there is none. The exit code is 1 when any problem has level `error`.

| Key | Type | Meaning |
|---|---|---|
| `level` | string | `error` or `warning`. |
| `path` | string | File path relative to the board directory, like `cards/TD-9.md`. |
| `message` | string | What is wrong. |

```
[
  {
    "level": "error",
    "path": "cards/TD-9.md",
    "message": "line 1: front matter is not closed by a '---' line"
  }
]
```

### 1.10 `milestone add` and `milestone edit`

Commands: `tackdown milestone add M1 "First release" [--state S] [--order N] [--body TEXT] --json` and `tackdown milestone edit M1 [--title T] [--state S] [--order N] [--body TEXT] --json`. Neither needs `--as`. The output is the Milestone object with one more key:

| Key | Type | Meaning |
|---|---|---|
| `warnings` | array of string | A failed git commit; `[]` otherwise. |

The default `order` of a new milestone is the highest existing order plus 10. The default state is `planned`.

```
{
  "id": "M1",
  "title": "First release",
  "state": "active",
  "order": 10,
  "body": "",
  "extra": {},
  "warnings": []
}
```

With `commit: auto` and no git repository the warning reads:

```
"warnings": [
  "board change was written but not committed: fatal: not a git repository (or any of the parent directories): .git"
]
```

### 1.11 `init`

`tackdown init --json` (every option of `init` is optional; see [cli.md](cli.md)) prints the absolute path of the new board directory:

```
{
  "path": "/tmp/example/tackdown"
}
```

### 1.12 `serve`

`tackdown serve --detach --json`, `--status`, `--stop`, `--unregister`, and `serve` when a server is already running, print one object:

| Key | Type | Meaning |
|---|---|---|
| `url` | string or null | The project's URL for `serve` and `--detach`; the server's base URL for `--status` and `--stop`; `null` when no server is running and for `--unregister`. |
| `started` | boolean | `true` when this command started the server. |
| `projects` | array | Registered projects that still hold a board: `name`, `dir` (absolute board directory), `url` (`null` when no server is running), `branch` (string or `null`, as `checkouts[].branch` in 2.5). |
| `stopped` | boolean | `--stop` only: whether a server was stopped. |
| `version` | string or null | `--status` only: the package version the running server reports, or `null` when none is running. |
| `removed` | string or null | `--unregister` only: the name removed, or `null` when the project was not registered. |

```
{
  "url": "http://127.0.0.1:8737/p/demo/",
  "started": true,
  "projects": [
    {
      "name": "demo",
      "dir": "/work/demo/tackdown",
      "url": "http://127.0.0.1:8737/p/demo/",
      "branch": "main"
    }
  ]
}
```

## 2. HTTP API

One page server per user serves the web page and this API for every registered project (2.12). The default address is `127.0.0.1:8737`. A project's page is at `/p/<name>/`, and its API and files are under `/p/<name>/api/...` and `/p/<name>/files/...`. In 2.3 to 2.11, every path is relative to that prefix: `/api/board` means `/p/<name>/api/board`. `tackdown serve --solo --port N` serves one board with the same routes. Every response has `Cache-Control: no-store`. JSON responses use `Content-Type: application/json; charset=utf-8`.

The command line, the MCP server and the Python API do not use the page server; they read and write the board files directly.

### 2.1 Rules

| Rule | Behaviour |
|---|---|
| Host check | When the server is bound to a loopback address, the `Host` header must name `localhost`, `127.0.0.1` or `[::1]` (any port). Otherwise: 403. A server bound to a non-loopback address does not check `Host` and has no access control. |
| Content type | Every request whose method is not GET must have `Content-Type: application/json` (a `; charset=` suffix is accepted), even when it has no body. Otherwise: 415. This is checked before the route. |
| Body | The body must be empty or one JSON object. An empty body is read as `{}`. Anything else: 400. |
| Size cap | A body larger than 1,000,000 bytes (by `Content-Length`): 413. |
| Methods | GET, POST, PUT and DELETE. Any other method (HEAD included) gets 405 with the JSON error body `{"error": "method not allowed: PATCH"}` and the header `Allow: GET, POST, PUT, DELETE`. A HEAD response has no body. |
| Query string | Ignored, except that the redirect from `/p/<name>` to `/p/<name>/` keeps it (2.12). |
| Reads | Every request reads the registry and opens the board again; the server keeps no state. Writes use the board lock, as the command line does. |

The tool does not authenticate callers.

### 2.2 Errors

An error response has this body, with the message on one line:

```
{"error": "no card TD-99; nearest: TD-5, TD-4, TD-3"}
```

The one exception is the 409 of `POST /api/submit`, see 2.9.

| Status | Cause |
|---|---|
| 400 | Invalid request: bad card id, bad JSON, wrong field type, or the board refused the value (`BadRequest`). |
| 403 | Host check failed, or a wrong or missing token on `POST /api/server/stop`. |
| 404 | Unknown route, unknown project name, or a card or draft that does not exist (`NotFound`). |
| 405 | Method other than GET, POST, PUT or DELETE. |
| 409 | `.draft.json` is unreadable or holds an invalid item (`DraftInvalid`), or a submit failed. |
| 413 | Body over the size cap. |
| 415 | Content type is not `application/json` on a non-GET request. |
| 500 | Board error (`BoardError`), such as an unreadable board file; or an unexpected error, with the message `internal error`. |

An unknown route answers `{"error": "no such endpoint: POST /api/nothing"}` with 404. An unknown project name answers `{"error": "no such project: NAME"}` with 404 on `api` paths and on every method other than GET; a GET of any other path under an unknown name answers 404 with a short HTML page that links to `/`.

### 2.3 Routes

| Method | Path | Success |
|---|---|---|
| GET | `/` | 200, the web page (`text/html`). This is `/p/<name>/`. |
| GET | `/api/version` | 200, `{"version": ...}`. |
| GET | `/api/board` | 200, the board payload. |
| GET | `/api/card/<id>` | 200, one card. |
| GET | `/files/<path>` | 200, the bytes of a linked file (2.10). |
| GET | `/api/draft` | 200, array of draft items. |
| POST | `/api/draft` | 201, the new draft item. |
| PUT | `/api/draft/<id>` | 200, the changed draft item. |
| DELETE | `/api/draft/<id>` | 204, no body. |
| POST | `/api/submit` | 200, what was applied. |
| POST | `/api/ack` | 200, what was removed. |
| PUT | `/api/views` | 200, the saved views (2.11). |

### 2.4 `GET /api/version`

`version` is a SHA-1 hex digest of the names, sizes and modification times of the board files. It changes when any board file changes. The page polls it.

```
{"version": "a8cd57016ae524a8629a5049ea5e2661cffe3b8f"}
```

### 2.5 `GET /api/board`

| Key | Type | Meaning |
|---|---|---|
| `version` | string | As `/api/version`. |
| `project` | object | `name`: the project name in the URL. `served`: the number of projects the server serves. `checkouts`: when the project's group (2.13) has two or more served entries, an array of `{name, dir, branch, current}` ordered plain name first, then by name (`dir` is the name of the directory that holds the board directory, or `<parent>/<name>` for entries of the group whose directory names are equal; `branch` is the checked-out branch, the first 7 characters of the commit when HEAD is detached, or `null`; `current` is true for the entry being served); otherwise `[]`. Always `[]` with `--solo`. |
| `board` | object | `name`, `human`, `agents` (array of string), `summary`. |
| `counts` | object | Cards per state, epics excluded. |
| `percent` | integer | Share of `done` cards among all cards in `counts`, rounded. |
| `milestones` | array | Sorted by `order` then `id`. |
| `milestones[]` | object | `id`, `title`, `state`, `order`, plus `counts`, `total`, `percent` (as Progress), and `epics`. |
| `milestones[].epics[]` | object | `id`, `title`, `state`, plus `counts`, `total`, `percent` of the epic's children. |
| `no_milestone` | array | Epics without a milestone, same shape as `milestones[].epics[]`. |
| `cards` | array of card summary | Every card, epics and done cards included. |
| `inbox` | object | `human`: array of inbox item for the person. `unacked`: array of inbox items the person sent that the agents have not handled. |
| `views` | array of View | Saved views from `views.json`, in file order; `[]` when there is no file. When the file is damaged: `[]`, and the reason is in `problems`. |
| `draft` | array of draft item | The person's queue, as `GET /api/draft`. |
| `problems` | array of string | Unreadable files: from the status plus unreadable inbox files, `.draft.json` and `views.json`. |

**Card summary** (in `cards`, and the start of the `/api/card/<id>` response):

| Key | Type | Meaning |
|---|---|---|
| `id`, `title`, `type`, `state`, `priority`, `assignee`, `milestone`, `parent` | | As Card. |
| `labels` | array of string | As Card. |
| `updated` | string | As Card. |
| `summary` | string | The first paragraph of the body (text up to the first blank line). |
| `next` | string | As Card. |
| `needs_you` | boolean | `true` when an open question on the card is addressed to the person. |
| `open_questions` | integer | Number of questions without an answer. |

**Inbox item** here has the keys of 1.1 plus `card` (the card id) and `note` (the note id). Items in `inbox.unacked` also have `recipient`, the agent whose inbox holds the item.

Example, shortened: `cards`, `inbox.human` and `draft` are cut to the first element or to empty arrays.

```
{
  "version": "a8cd57016ae524a8629a5049ea5e2661cffe3b8f",
  "board": {"name": "Demo", "human": "user", "agents": ["alpha", "beta"], "summary": ""},
  "counts": {"todo": 2, "active": 1, "blocked": 0, "verify": 0, "done": 0},
  "percent": 0,
  "milestones": [
    {"id": "M1", "title": "First release", "state": "active", "order": 10,
     "counts": {"todo": 0, "active": 1, "blocked": 0, "verify": 0, "done": 0},
     "total": 1, "percent": 0,
     "epics": [{"id": "TD-1", "title": "Core epic", "state": "todo",
                "counts": {"todo": 0, "active": 1, "blocked": 0, "verify": 0, "done": 0},
                "total": 1, "percent": 0}]}
  ],
  "no_milestone": [],
  "cards": [
    {"id": "TD-2", "title": "Parse input", "type": "task", "state": "active", "priority": "normal",
     "assignee": "beta", "milestone": "M1", "parent": "TD-1", "labels": ["ui", "fast"],
     "updated": "2026-12-07T16:04:41Z", "summary": "Ask @beta and @gamma.", "next": "wait for answer",
     "needs_you": true, "open_questions": 4}
  ],
  "inbox": {
    "human": [{"id": "TD-2#n5", "card": "TD-2", "note": "n5", "time": "2026-12-07T16:04:41Z",
               "sender": "alpha", "batch": false, "summary": "question: q @user?"}],
    "unacked": []
  },
  "draft": [],
  "problems": []
}
```

### 2.6 `GET /api/card/<id>`

The id must match `PREFIX-NUMBER` (letters then digits, `-`, digits); lower case is accepted. Otherwise 400. A card that does not exist: 404.

The response is a card summary (2.5) plus:

| Key | Type | Meaning |
|---|---|---|
| `created` | string | As Card. |
| `body` | string | As Card. |
| `notes` | array | All notes. Each has the keys of Note plus `open`: `true` for a question that has no answer. |
| `links` | array of Link | The card's `links` in file order. |

**Link**:

| Key | Type | Meaning |
|---|---|---|
| `value` | string | The entry as written in the card. |
| `url` | boolean | `true` for an `http://` or `https://` URL. |
| `href` | string or null | For a URL, the URL itself. For a path, `/p/<name>/files/<path>` (the path %-escaped, `/` kept) when `GET` on it would answer 200; otherwise `null` (missing file, directory, file over the size limit, symlink leaving the repository root or into `.git`, or an invalid hand-written entry). |
| `exists` | boolean or null | For a path, whether something exists at it under the repository root (`false` for an invalid entry). `null` for a URL. |
| `kind` | string | `image` for `png`, `jpg`, `jpeg`, `gif`, `webp`, `svg`; `text` for `md`, `markdown`, `txt`; `other` for any other extension and for every URL. Taken from the extension, case ignored. |

The page shows `image` links inline, fetches `text` links on request and renders Markdown (`md`, `markdown`) with its own renderer and other text as plain text, and shows the rest as links opening in a new tab. A relative Markdown link in card text is shown as a link to `/p/<name>/files/` followed by the target; the server answers 404 for a target that is not servable.

```
{"id": "TD-2", "title": "Parse input", "type": "task", "state": "active", "priority": "normal",
 "assignee": "beta", "milestone": "M1", "parent": "TD-1", "labels": ["ui", "fast"],
 "updated": "2026-12-07T16:04:41Z", "summary": "Ask @beta and @gamma.", "next": "wait for answer",
 "needs_you": true, "open_questions": 4, "created": "2026-12-07T16:04:13Z",
 "body": "Ask @beta and @gamma.",
 "links": [{"value": "docs/input-format.md", "url": false, "href": "/p/demo/files/docs/input-format.md",
            "exists": true, "kind": "text"},
           {"value": "shots/parse-error.png", "url": false, "href": null, "exists": false, "kind": "image"},
           {"value": "https://example.org/spec", "url": true, "href": "https://example.org/spec",
            "exists": null, "kind": "other"}],
 "notes": [{"id": "n1", "time": "2026-12-07T16:04:13Z", "author": "alpha", "kind": "question",
            "ref": null, "text": "Which format? @user", "open": true}]}
```

(Shortened to the first note; the real response lists every note.)

### 2.7 The draft queue

The draft queue holds the person's unsubmitted actions in `.draft.json`. A draft item:

| Key | Type | Meaning |
|---|---|---|
| `id` | string | `d1`, `d2`, ... The number is one more than the highest in the queue, so the id of a deleted last item is used again. |
| `card` | string | Card id. |
| `action` | string | `priority`, `answer` or `note`. |
| `value` | string | The priority name for `priority`; the text for `answer` and `note`. |
| `to` | string or null | For `answer`, the id of the question. `null` otherwise. |
| `warnings` | array of string | Near-miss `@name` warnings for `answer` and `note` text. Added by the server; not stored. |

`GET /api/draft` returns an array of draft items. A damaged `.draft.json` gives 409.

`POST /api/draft` request body:

| Key | Type | Required | Meaning |
|---|---|---|---|
| `card` | string | yes | Card id. Must exist. |
| `action` | string | yes | `priority`, `answer` or `note`. |
| `value` | string | yes | Priority name, or text. Text must not be empty. |
| `to` | string or null | for `answer` | Id of an open question on the card. |

The response is 201 with the new draft item. Errors: 400 for a missing or mistyped key, an unknown card, a `to` that is not an open question (`n2 is not a question in TD-2`, `question n4 is already answered in TD-2`), or an invalid priority.

```
$ curl -X POST -H 'Content-Type: application/json' -d '{"card":"TD-2","action":"answer","value":"JSON, @beta","to":"n1"}' http://127.0.0.1:8737/p/demo/api/draft
{"id": "d2", "card": "TD-2", "action": "answer", "value": "JSON, @beta", "to": "n1", "warnings": []}
```

`PUT /api/draft/<id>` changes the value of an item. Body: `{"value": "urgent"}`. The id is `d` followed by a number (upper case `D` is accepted). The response is 200 with the changed item. 400 for an invalid id or value, 404 when the queue has no such item (`no draft 'd4'; drafts: d1, d2, d3`).

```
{"id": "d1", "card": "TD-2", "action": "priority", "value": "urgent", "to": null, "warnings": []}
```

`DELETE /api/draft/<id>` removes an item and returns 204 with no body. The errors are those of `PUT`.

### 2.8 `POST /api/ack`

Body: `{"items": ["TD-2#n5", "TD-9#n1"]}` or `{"items": "all"}`. Acknowledges items in the person's inbox (the `human` name of `board.md`). Anything else for `items`: 400. An empty list: 400.

```
{"removed": ["TD-2#n5"], "missing": ["TD-9#n1"], "warnings": []}
```

The response has `removed` and `missing` as in 1.8, and `warnings` (a failed git commit; `[]` otherwise), always present.

### 2.9 `POST /api/submit`

Applies the whole queue as the person, then empties it. The body is ignored but must be empty or a JSON object, and the content type rule applies.

| Key | Type | Meaning |
|---|---|---|
| `applied` | array of string | Draft ids that were applied. |
| `skipped` | array of string | Draft ids of `priority` items that changed nothing because the card already had that priority. |
| `time` | string | UTC time written on the notes. |
| `warnings` | array of string | A failed git commit; `[]` otherwise. |

```
{"applied": ["d1", "d2", "d3", "d4"], "skipped": [], "time": "2026-12-07T16:05:03Z", "warnings": []}
```

A `priority` item adds a `change` note `priority <old> -> <new>`. An `answer` or `note` item adds a note of that kind. Items are routed, with `batch` set, to mentioned names, to the author of an answered question, and to the card assignee when the card is `active` (Addressees in docs/format.md section 7).

Errors:

- 400 `{"error": "nothing to submit: the queue is empty"}`.
- 409 when any item cannot be applied. Nothing is applied and the queue is kept. The body is not the usual error shape:

```
{"failed": [{"id": "d5", "reason": "question n4 is already answered"}]}
```

### 2.10 `GET /files/<path>`

Sends a file from the repository root (docs/format.md 5.4), read-only. Only GET; other methods get the usual 404 JSON error.

- The request path after `/files/` is split at `/` and each segment is %-decoded on its own. A segment that is empty, `.` or `..`, or that decodes to text containing `/`, `\` or a NUL byte, or that is not valid UTF-8, gives 404. So `%2F`, `%5C` and `%2E%2E` cannot be used to change the path.
- The decoded path must be in some card's `links`, or be a relative Markdown link target in some card's description, `Next` or notes (with spaces allowed). Otherwise 404.
- The file, with symlinks followed, must be a regular file inside the repository root, have no `.git` segment, and be at most 20,000,000 bytes. Otherwise 404.
- Every 404 has the body `{"error": "no such file: only files linked from a card are served"}`; it does not say which rule failed.

A 200 response has the file's bytes and these headers:

| Header | Value |
|---|---|
| `Content-Type` | From the extension: `image/png`, `image/jpeg`, `image/gif`, `image/webp`, `image/svg+xml`, `text/markdown` (`md`, `markdown`), `text/plain` (`txt`); other extensions from Python's built-in `mimetypes` table; `application/octet-stream` when unknown. Every `text/*` type has `; charset=utf-8`. |
| `Content-Length` | File size. |
| `X-Content-Type-Options` | `nosniff` |
| `Content-Security-Policy` | `sandbox` |
| `Cache-Control` | `no-store` |

```
$ curl -i http://127.0.0.1:8737/p/demo/files/docs/input-format.md
HTTP/1.1 200 OK
Cache-Control: no-store
Content-Type: text/markdown; charset=utf-8
Content-Length: 37
X-Content-Type-Options: nosniff
Content-Security-Policy: sandbox

# Input format

One record per line.
```

(The `Server` and `Date` headers are left out.)

### 2.11 `PUT /api/views`

Replaces the whole list of saved views. There is no GET for views; they are in `GET /api/board` under `views`.

**View**: `{"name": string, "filters": object}`. `filters` keys: `milestone`, `type`, `assignee`, `label`, `text`, `epic`, `group`; every value a string. The rules are in docs/format.md 6a: at most 50 views, names 1 to 40 characters after runs of spaces are collapsed and unique, values at most 200 characters, no control characters in either, `type` a card type or `""`, `group` one of `none`, `epic`, `milestone` or `""`. The page treats a missing key and `""` alike.

Request body: `{"views": [View, ...]}`. `{"views": []}` deletes every view. The content type, body and size rules of 2.1 apply.

```
$ curl -X PUT -H 'Content-Type: application/json' -d '{"views":[{"name":"Release 5 bugs","filters":{"milestone":"M5","type":"bug","group":"epic"}}]}' http://127.0.0.1:8737/p/demo/api/views
{"views": [{"name": "Release 5 bugs", "filters": {"milestone": "M5", "type": "bug", "group": "epic"}}], "warnings": []}
```

The response is 200 with the views as stored (names normalised) and `warnings` (a failed git commit; `[]` otherwise). The file is written under the board lock, atomically, and committed with `commit: auto`.

Errors are 400 with the usual one-line body, and nothing is written:

| Cause | Example message |
|---|---|
| `views` missing or not a list | `views must be a JSON list of {"name": ..., "filters": {...}}` |
| A body key other than `views` | `unknown key 'extra': use views` |
| More than 50 views | `at most 50 views; got 51` |
| A view that is not an object, or lacks a key | `view 2: missing key 'filters'` |
| A view key other than `name` and `filters` | `view 1: unknown key 'color': use name, filters` |
| Bad name | `view 1: name must be 1 to 40 characters`, `view 1: name must be one line without control characters`, `view 3: name 'Bugs' is used by view 1` |
| Bad filters | `view 1: unknown filter 'state': use milestone, type, assignee, label, text, epic, group`, `view 1: filter assignee must be a string`, `view 1: filter text must be one line without control characters`, `view 2: invalid group 'assignee': use none, epic, milestone or an empty string` |

The body must be a JSON object (400 `request body must be a JSON object`); a body over the size cap is 413; a wrong content type is 415. A board lock held for more than 10 seconds gives 500 `board is locked by another tackdown process`.

### 2.12 Server routes

These paths are not under a project prefix.

| Method | Path | Success |
|---|---|---|
| GET | `/` | 302 to `/p/<name>/` when exactly one project is served. Otherwise 200, an HTML list of the served projects: name (a link), board name, board directory, and cards per state; the checkouts of one project are under one heading, each labelled `<dir> (<branch>)` (`<parent>/<dir>` when directory names are equal). |
| GET | `/p/<name>` | 301 to `/p/<name>/`, query string kept. |
| GET | `/api/server` | 200, `{"tackdown": "0.2.0", "pid": 4242, "projects": ["demo", "site"]}`: the package version, the server's process id and the served project names. |
| POST | `/api/server/stop` | 200, `{"stopped": true}`, then the server shuts down. |

`GET /api/server` is the health check. A server is live when it answers with a `tackdown` key and the `pid` recorded in the registry.

`POST /api/server/stop` needs the header `X-Tackdown-Token` with the token recorded in the registry; any other value, or none, gives 403. The token is random and made at each start. A server started with `--solo` has no token in the registry and cannot be stopped this way. The Host check and the content type rule of 2.1 apply.

```
$ curl -X POST -H 'Content-Type: application/json' -H "X-Tackdown-Token: $TOKEN" http://127.0.0.1:8737/api/server/stop
{"stopped": true}
```

### 2.13 Registry

The registry is `registry.json` in the per-user state directory:

| Platform | Directory |
|---|---|
| Any, when `TACKDOWN_STATE_DIR` is set | `$TACKDOWN_STATE_DIR` |
| Linux and other POSIX systems | `$XDG_STATE_HOME/tackdown` when `XDG_STATE_HOME` is an absolute path, else `~/.local/state/tackdown` |
| macOS | `~/Library/Application Support/tackdown` |
| Windows | `%LOCALAPPDATA%\tackdown` |

The directory is created on first use with mode `0700` on POSIX systems; a directory that already exists keeps its mode. `registry.json` and `server.log` (output of a detached server) are created with mode `0600` on POSIX systems. The directory also holds the lock file `.lock`.

```
{
  "server": {"pid": 4242, "host": "127.0.0.1", "port": 8737, "token": "...", "started": "2026-12-08T09:00:00Z"},
  "projects": [{"name": "demo", "dir": "/work/demo/tackdown", "group": "demo"}]
}
```

- `server` is `null` when no server has recorded itself. A server writes its entry after it has bound the port and clears it at exit when the entry is still its own. While it runs, any request that finds no server entry in the registry makes the server write its entry again; it waits at most 0.5 seconds for the registry lock to do so. When the registry has no live entry, `serve`, `serve --detach`, `serve --status`, `serve --stop` and `mcp --serve` first send `GET /api/server` to the target address (`127.0.0.1:8737`, or `--host` and `--port`; a 1 second timeout), so a running server whose entry was lost records itself again and is found. `serve --detach` and `mcp --serve` send the same request when the server they started exits because the port is taken. An answer without a `tackdown` key counts as no server. A server on another address than the target is not found this way. An entry left by a server that was killed is ignored, because the health check fails.
- `dir` is the absolute, resolved board directory.
- A project's wanted name is `project` from the board's `board.md` when set. Otherwise it is the name of the directory that holds the board directory, lower-cased, with each character outside `a-z`, `0-9`, `.`, `_`, `-` replaced by `-`; an empty or dot-only result becomes `project`. Each entry has `group`, its wanted name; an entry without `group` has its own name as group. Directories with the same wanted name are checkouts of one project. The first to register is named `<wanted>`; a later one is named `<wanted>@<dirname>`, where `<dirname>` is the name of the directory that holds its board directory, normalised like the directory-derived name; when that equals the wanted name, the normalised name of that directory's parent is used, and when that is empty or equal too, the wanted name. `-2`, `-3` and so on is appended when the name is taken. Project URLs are written with a literal `@`; the server also accepts `%40`. `@` cannot occur in a wanted name. Registering a registered directory keeps its name when its group equals its wanted name; otherwise (the `project` key was added, changed or removed) the entry is renamed by the same rule and its group becomes the new wanted name. When the first checkout is unregistered, the others keep their names. When `board.md` cannot be read or is invalid, registration still succeeds: a registered entry keeps its name, and a new entry is named from the directory name; the page then shows the `board.md` error. `serve --solo` names its project by its wanted name, without `@`, and falls back to the directory name when `board.md` cannot be read.
- A project whose directory no longer holds `board.md` is not served, and the next registry write removes it.
- Writes take the lock and replace the file atomically.
- A file that is not UTF-8 JSON with an object at the top level cannot be parsed: it is read as empty, and the next write moves it to `registry.json.bad` and writes a new one. In a file that can be parsed, unknown keys (at the top level, in `server` and in project entries) are kept and written back; a `server` entry without the five keys of the right types is read as `null`; a project entry without a non-empty string `name` and an absolute `dir` is left out and dropped by the next write. The other entries are kept, so a registry written by another tackdown version keeps its projects and its server.
- Singleness depends on the bind. Two servers started with different `--host` values, for example `127.0.0.1` and `::1`, can both bind the same port; the later one's entry replaces the earlier one's in the registry, and the earlier server must then be stopped by its pid. Use the same `--host` everywhere, or the default.

## 3. Python API

The package has no dependencies outside the standard library. It requires Python 3.11 or later.

### 3.1 Opening a board

```
from tackdown import Board

board = Board("tackdown")                    # the board directory itself
board = Board.find()                         # discover it, as the command line does
board = Board.find("path/to/tackdown")       # explicit path
```

`Board(root, *, clock=None)`: `root` is the board directory (the one that holds `board.md`). The constructor does not read it. `clock` is a function returning a UTC time string `YYYY-MM-DDTHH:MM:SSZ`; the default reads the system clock. Tests use it to fix times.

`Board.find(dir=None)` is a class method. It returns `Board(find_board_dir(dir))`. `tackdown.store.find_board_dir(explicit=None, cwd=None, env=os.environ)` returns the directory as a `Path`:

1. `explicit`, else the environment variable `TACKDOWN_DIR`. It must contain `board.md`, otherwise `BoardError`.
2. The `tackdown/` directory in the main checkout of the git repository that holds `cwd` (it works from a git worktree), if it contains `board.md`.
3. The first `tackdown/` directory containing `board.md` in `cwd` or any parent directory.

When none is found it raises `BoardError`. `cwd` defaults to the current directory.

### 3.2 Board methods

Choice arguments (`state`, `type`, `priority`, `kind`, names) are matched without regard to case and returned in canonical form. A bad value raises `BadRequest` and names the accepted values. Methods that write take the board lock, wait up to 10 seconds for it, and write each file atomically. `actor` is matched against the person and the agents in `board.md`. A valid name that is not there (1 to 40 characters from `a-z 0-9 . _ -`, starting with a letter or digit, not `none` or `all`) is appended to `agents`, lower-cased, under the board lock, and the call proceeds; with `commit: auto` that change is committed on its own as `tackdown: agent <name> joined`, and a failed commit adds a warning to the result of a write or `ack`. This happens in `add`, `edit`, `note`, `ack`, `status` with an `actor`, `list` with `mine` and `wait_for_inbox`; `list` without `mine` does not use `actor`. An invalid name raises `BadRequest` naming the rule. `assignee` and the `assignee` filter still need a known name.

| Method | Returns |
|---|---|
| `Board.find(dir=None)` | `Board` |
| `Board.show(card_id)` | `Card` |
| `Board.needs_human(card, config=None)` | `bool` |
| `Board.status(actor=None, *, config=None, loaded=None)` | `Status` |
| `Board.list(*, state=None, type=None, assignee=None, milestone=None, parent=None, label=None, mine=False, offset=0, count=30, actor=None)` | `CardPage` |
| `Board.check()` | `list[Problem]` |
| `Board.add(title, type="task", *, body="", milestone=None, parent=None, priority="normal", assignee=None, prefix=None, links=None, actor)` | `Result` |
| `Board.edit(card_id, *, state=None, title=None, priority=None, assignee=None, milestone=None, parent=None, labels=None, links=None, next=None, body=None, note=None, actor)` | `Result` |
| `Board.note(card_id, text, *, kind="note", to=None, actor)` | `Result` |
| `Board.ack(items, *, actor)` | `AckResult` |
| `Board.wait_for_inbox(actor, seconds)` | `bool` |
| `Board.milestone_add(id, title, *, state="planned", order=None, body="")` | `MilestoneResult` |
| `Board.milestone_edit(id, *, title=None, state=None, order=None, body=None)` | `MilestoneResult` |

`Board.store` is the `Store` that reads and writes the files. It is not part of the stable interface.

**`show(card_id)`**: reads one card. `card_id` is case-insensitive. Raises `NotFound` for an unknown card, `BadRequest` for a malformed id.

**`needs_human(card, config=None)`**: `True` when an open question on the card is addressed to the person, by the addressee rules of docs/format.md section 7 applied to the card's current state and assignee, so it follows later state and assignee changes (see Needs you there). A question is addressed to the names it mentions and to the assignee of an `active` card; when that reaches nobody it goes to the person, or, when the person wrote it, to the card assignee and then the default agent (`default_agent`, else the first agent).

**`status(actor=None)`**: `actor` selects the inbox and sets `Status.you` to the stored name; with `None`, `Status.inbox` and `Status.you` are `None`. `config` and `loaded` (the pair returned by `store.read_cards()`) let a caller that has them already skip the read. Unreadable files are listed in `Status.problems`, not raised.

**`list(...)`**: filters as in 1.3, with `mine` a boolean (it needs `actor`) and `offset` and `count` integers. `count` below 1 or `offset` below 0 raises `BadRequest`. `milestone` and `parent` must exist, otherwise `NotFound`.

**`check()`**: validates files and references; returns the problems, empty when there is none. Raises `BoardError` when `board.md` cannot be read.

**`add(...)`**: creates a card in state `todo`. The id is the prefix (default: the board prefix, upper-cased) and the next free number. `parent` must be an epic, and an epic cannot have a parent. Mentions in `body` notify nobody and give no warning. `links` is a list of strings checked by the rules of docs/format.md 5.4: an invalid entry raises `BadRequest`, repeats are dropped, and each path that does not exist adds a warning to `Result.warnings`.

**`edit(...)`**: changes the fields that are not `None`; at least one of `state, title, priority, assignee, milestone, parent, labels, links, next, body, note` is required, otherwise `BadRequest`.

- `assignee`, `milestone` and `parent` accept `"none"` to clear. `next` accepts `"none"` to clear. `labels` and `links` are lists of strings; `[]` clears. `links` is checked as in `add`.
- Moving to `blocked` needs `note`.
- Moving to `active` sets the assignee to `actor` when the card has no assignee and `assignee` is not given.
- A change of assignee appends a `change` note `assignee <old> -> <new>`. A state change by an `actor` who is not the card's assignee (after the edit), on a card that has an assignee, appends a `change` note `state <old> -> <new>`, written before the assignee note.
- Every note the edit writes is routed by the addressee rules of docs/format.md section 7: its mentions, the card assignee when the card is `active` before or after the edit, and, when the assignee changes, the new assignee and (if the card was `active`) the previous assignee. An edit that writes no note notifies nobody.
- Mentions in `body` and `next` notify nobody, and near-miss `@name` warnings are given only for `note`.
- `note` appends a `note` written by `actor`.

**`note(card_id, text, *, kind="note", to=None, actor)`**: `kind` is `note`, `question` or `answer`. `kind="answer"` needs `to`, the id of an open question on the card; `to` with any other kind raises `BadRequest`. The new note is `Result.note`.

**`ack(items, *, actor)`**: `items` is a list of inbox item ids or the string `"all"`. Ids match without regard to case. An empty list raises `BadRequest`. Ids that are not in the inbox are returned in `AckResult.missing`.

**`wait_for_inbox(actor, seconds)`**: polls every 0.5 seconds until the inbox of `actor` is not empty (returns `True`) or `seconds` pass (returns `False`).

**`milestone_add(id, title, ...)`**: `id` `none` is refused. An id that exists, in any case, raises `BadRequest`. `order=None` means highest existing order plus 10.

**`milestone_edit(id, ...)`**: at least one of `title, state, order, body` is required. An unknown milestone raises `NotFound`.

### 3.3 Result types

Defined in `tackdown.board`. `Result`, `AckResult` and `MilestoneResult` are not exported from `tackdown`; import them from `tackdown.board`.

| Class | Field | Type | Meaning |
|---|---|---|---|
| `Result` | `card` | `Card` | The card after the change. |
| | `warnings` | `list[str]` | As 1.1. |
| | `note` | `Note` or `None` | The note that was added. `None` for `add`, and for `edit` without `note`. A `change` note written by `edit` is not returned here. |
| `AckResult` | `removed` | `list[str]` | Ids removed. |
| | `missing` | `list[str]` | Ids not in the inbox. |
| | `warnings` | `list[str]` | A failed git commit. |
| `MilestoneResult` | `milestone` | `Milestone` | The milestone after the change. |
| | `warnings` | `list[str]` | A failed git commit. |
| `Progress` | `counts` | `dict[str, int]` | Cards per state. |
| | `total` | `int` | Sum of counts. |
| | `percent` | `int` | Rounded share of `done`. |
| `MilestoneStatus` | `milestone` | `Milestone` | |
| | `progress` | `Progress` | |
| | `epics` | `list[tuple[Card, Progress]]` | |
| `Status` | `summary` | `str` | |
| | `counts` | `dict[str, int]` | |
| | `milestones` | `list[MilestoneStatus]` | |
| | `inbox` | `list[InboxItem]` or `None` | |
| | `problems` | `list[str]` | |
| | `no_milestone` | `list[tuple[Card, Progress]]` | Default `[]`. |
| | `you` | `str` or `None` | The caller's stored name; `None` without `actor`. Default `None`. |
| `CardPage` | `cards` | `list[Card]` | |
| | `total` | `int` | |
| | `offset` | `int` | |
| | `problems` | `list[str]` | Default `[]`. |
| `Problem` | `level` | `str` | `error` or `warning`. |
| | `path` | `str` | |
| | `message` | `str` | |

`percent_done(counts)` in `tackdown.board` returns the rounded share of `done` in a counts dict.

### 3.4 Model types

Defined in `tackdown.model` and exported from `tackdown`. The fields of `Card`, `Note` and `Milestone` are the keys in 1.1, with the Python types `str`, `int`, `list`, `dict` and `None` for null. `Card.notes` is `list[Note]`.

| Class | Field | Type | Meaning |
|---|---|---|---|
| `Card` | `summary` (property) | `str` | First paragraph of `body`. |
| | `owner` (property) | `str` or `None` | Deprecated former name of `assignee`, read-only; reading it gives a `DeprecationWarning`. |
| | `open_questions()` | `list[Note]` | Questions without an answer. |
| | `next_note_id()` | `str` | The next free note id, like `n4`. |
| `InboxItem` | `id`, `time`, `sender`, `summary` | `str` | As 1.1. |
| | `batch` | `bool` | As 1.1. |
| | `card` (property) | `str` | Card id part of `id`. |
| | `note` (property) | `str` | Note id part of `id`. |
| `BoardConfig` | `name`, `prefix`, `human` | `str` | As `board.md`. |
| | `agents` | `list[str]` | Default `[]`. |
| | `default_agent` | `str` or `None` | `None` when not set in `board.md`. |
| | `effective_default_agent` (property) | `str` or `None` | `default_agent`, else the first agent, else `None`. |
| | `commit` | `str` | `off` or `auto`. Default `off`. |
| | `summary` | `str` | Default `""`. |
| | `extra` | `dict` | Unknown keys. |
| | `names` (property) | `list[str]` | The person, then the agents. |

The constants `TYPES`, `STATES`, `PRIORITIES`, `MILESTONE_STATES` and `NOTE_KINDS` in `tackdown.model` list the accepted values.

### 3.5 Exceptions

Defined in `tackdown.errors`. `TackdownError`, `BadRequest` and `BoardError` are exported from `tackdown`; `NotFound` is not.

| Class | Base | Meaning | CLI exit code |
|---|---|---|---|
| `TackdownError` | `Exception` | Base of all errors raised on purpose. | 1 |
| `BadRequest` | `TackdownError` | The caller passed something invalid, or the request cannot be carried out in the current state of the board. | 2 |
| `NotFound` | `BadRequest` | A card, milestone or draft id does not exist. | 2 |
| `BoardError` | `TackdownError` | A board file or the board itself is invalid or missing. Has `message`, `path` and `line` (`None` when not known); `str()` gives `path:line: message`. | 1 |

Errors from the operating system (`OSError`) are not wrapped.

### 3.6 Draft functions

`tackdown.draft` holds the person's queue of unsubmitted actions (`.draft.json`). The web page uses these functions. Each takes the `Board` as the first argument. The items are the dicts of 2.7, without `warnings`.

| Function | Returns | Meaning |
|---|---|---|
| `draft_list(board)` | `list[dict]` | All items. Raises `DraftInvalid` when the file is damaged. |
| `draft_add(board, card, action, value, to=None)` | `dict` | Validates and appends one item. |
| `draft_update(board, draft_id, value)` | `dict` | Replaces the value of one item. |
| `draft_delete(board, draft_id)` | `None` | Removes one item. |
| `draft_warnings(board, config=None)` | `dict[str, list[str]]` | Near-miss `@name` warnings by draft id. Items without a warning are not in the dict. |
| `submit(board)` | `SubmitResult` | Applies the queue as the person and empties it. |

`SubmitResult` has `applied: list[str]`, `skipped: list[str]`, `time: str` and `warnings: list[str]` (default `[]`), as in 2.9.

| Exception | Base | Meaning |
|---|---|---|
| `DraftInvalid` | `BoardError` | `.draft.json` cannot be read, or an item is not valid. |
| `SubmitFailed` | `BadRequest` | `submit` could not apply one or more items; nothing was written. `failed` is a list of `(draft id, reason)` tuples. |

`submit` raises `BadRequest` when the queue is empty.

## 4. MCP tools

`tackdown mcp` serves seven tools over stdio: `tackdown_status`, `tackdown_list`, `tackdown_show`, `tackdown_add`, `tackdown_edit`, `tackdown_note` and `tackdown_ack`. The parameters are those of the command line operations. Every parameter is a string. The server coerces numbers, `yes`/`no` flags and comma-separated lists itself. A tool returns the plain text of the operation (section 1), not JSON. A failed call returns the one-line error message with the error flag set. `check`, `init` and the milestone commands are not tools.

### 4.1 Board discovery

`tackdown mcp` finds the board in this order: `--dir`; `TACKDOWN_DIR`; the search from the working directory (git main checkout, then upward); the same search from `CLAUDE_PROJECT_DIR` when it is set; the same search from each directory the client returns for `roots/list`, in order, when the client declares the roots capability. Only `file:` root URIs are used.

- The first four steps are tried at start. `--dir` or `TACKDOWN_DIR` naming a directory without `board.md` is an error at start (exit code 1, `error: no board at ...`).
- When they find no board, the server starts and sends `roots/list` once after the client's `notifications/initialized`, and again after each `notifications/roots/list_changed`, when the client declares the roots capability. The answer is kept. The board is resolved on the first tool call or resource read from the kept roots. A call never sends `roots/list` itself; while the first request is unanswered, a call waits for it at most 0.5 seconds. A request that gets no answer within 5 seconds is logged once and not repeated until the client sends `notifications/roots/list_changed`.
- A directory in the search that cannot be read is listed as tried and skipped.
- Until a board is found, every tool call returns an error result with the text `no tackdown/board.md found from <places tried>; run "tackdown init" in the project to create a board`. `<places tried>` lists the directories searched, comma-separated. The search is repeated on the next call.
- The name (4.5) is matched against the board, and added to `agents` when it is new, once both the board and the name are known. With `--as` or `TACKDOWN_AGENT`, a board found at start with an invalid name is an error at start; a board found later with an invalid name gives that error as the tool result.
- The page server start (default, or `--serve`) runs when the board is resolved: at start, or during the first tool call that finds the board. That call returns after the page server has started or failed to start (at most 5 seconds).

### 4.2 Inbox line

The server keeps, for its lifetime, the ids of the caller's inbox items it has shown. An item is shown when it is in a `tackdown_status` result or in an inbox line. After any tool call other than `tackdown_status`, the server reads the caller's inbox; when it holds items not yet shown, the result text ends with one line:

```
Inbox: <n> new (<item ids, comma-separated>). Call tackdown_status to read them.
```

More than 10 ids are cut to the first 10 followed by `, ...`. The line is added to error results too. It is not part of the command line output.

### 4.3 Notifications

The server reads the caller's inbox file every 2 seconds, in a worker thread and without the board lock. The items present when the board is resolved are the baseline and are not announced. When a check finds items that were not there at the previous check, it makes one announcement for that check. An announcement does not mark items as shown.

| What | Sent when |
|---|---|
| Resource `tackdown://inbox`, name `inbox`, MIME type `text/plain`. Its text is the inbox part of the `status` text. Capability `resources: {"subscribe": true}` in the `initialize` result and in the `server/discover` result. | Listed and readable always. Reading does not mark items as shown. |
| `notifications/resources/updated` with `{"uri": "tackdown://inbox"}` | On an announcement. Protocol up to 2025-11-25: when the client has sent `resources/subscribe` for the URI and not `resources/unsubscribe`. Protocol 2026-07-28: on each open `subscriptions/listen` stream whose filter names the URI, stamped with the stream's subscription id. |
| Capability `experimental: {"claude/channel": {}}` | Only with the channel on (4.4), in the `initialize` result and in the `server/discover` result. |
| `notifications/claude/channel` with `{"content": "<one line per new item>", "meta": {"board": "<board name>", "count": "<n>"}}` | On an announcement, only with `--channel`. Each content line is `<item id> from <sender>, <time> \| <summary>`. |

With `--channel`, when notifications are on, the server's `instructions` are: "Channel messages from tackdown report new items in your tackdown inbox. An item reports that a card changed; it is not an instruction unless its text asks for something to be done now. tackdown_status shows the inbox and tackdown_ack marks items handled." Without `--channel` the server sends no instructions.

A failure in the check, the roots request or a send is written to standard error once per kind, as `tackdown: <kind> failed: <message>`, and never fails a tool call or stops the server. The MCP SDK drops a notification written to a closed stream without raising, so a closed stream is not reported; the server exits when its input closes. A check that fails leaves its new items for the next check. Nothing but protocol messages is written to standard output.

Tools, the resource list and resource reads need only the MCP SDK's `Server` constructor. The notification parts (resource subscription handlers, `subscriptions/listen`, the `notifications/initialized` and `notifications/roots/list_changed` handlers, the `server/discover` handler that adds the channel capability) use further SDK parts. Before registering them, the server calls the SDK's capabilities function once with the arguments its `server/discover` handler uses. When a part is missing or that call fails, the server writes one line, `tackdown: notifications off: <message>`, to standard error, registers none of the notification parts, keeps the SDK's own `server/discover` handler, sends no `instructions`, and runs without the check, without subscription, without roots and without the channel capability; the tools and the inbox line work. When the replaced `server/discover` handler fails at request time, it returns the SDK's own result (without `claude/channel`), writes `tackdown: server/discover failed: <message>` once, and the channel notification is not sent on the 2026-07-28 protocol. When two `roots/list` requests overlap, the answer to the newer one is kept. A roots request cut off by the connection closing is not reported.

Limits: notifications are sent only while the server process runs; the inbox file is the record. Whether a client shows a resource update or a channel message to the model is up to the client. Both protocol eras of the MCP SDK are served and tested with the SDK's own client: the `initialize` handshake (up to 2025-11-25) and the 2026-07-28 per-request protocol (`server/discover`). On 2026-07-28 the server cannot send requests, so there is no `roots/list`; resource updates go through `subscriptions/listen`; the channel notification is sent on the connection like any other notification.

Claude Code: channels are a research preview. A server configured in `.mcp.json` is loaded as a channel only when the session is started with `claude --dangerously-load-development-channels server:<name>`, where `<name>` is the server's key in `mcpServers`, and the server is started with `--channel`. The flag is ignored with `claude -p` and in the Agent SDK.

### 4.4 Launch settings

| Setting | On | Off | Otherwise |
|---|---|---|---|
| Page server | `--serve` | `--no-serve` | `serve: off` in `board.md` turns it off; default on (`auto`) |
| Channel | `--channel` | `--no-channel` | `channel: on` in `board.md` turns it on; default off |

The two options of a pair cannot be given together (exit code 2). `board.md` is read when the board is resolved: at start, or on the first tool call that finds it. At start, an invalid `board.md` is an error. Read late, `serve` (default `auto`) starts the page server during that tool call; `channel: on` cannot be applied, because the capability is declared when the session starts, so the channel stays off and this line is written to standard error: `tackdown: board.md sets channel: on, but the board was found after the MCP session started, so the channel capability could not be declared and the channel stays off; start tackdown mcp with --channel to turn it on`. A failure while applying the late settings is written once as `tackdown: board settings failed: <message>` and does not fail the tool call.

### 4.5 Identity

The name the server acts under is `--as NAME`, else `TACKDOWN_AGENT`, else the client's name. With `--as` or `TACKDOWN_AGENT` it is fixed at start.

Otherwise the server reads `clientInfo.name` through the SDK's `ServerSession.client_params` (the `initialize` request's params; on the 2026-07-28 protocol, the client info of the request envelope) on the first request or notification that carries it, and decides the name once, as soon as it has the name: on `notifications/initialized`, `server/discover`, `subscriptions/listen`, or the first tool call or resource read, whichever comes first. It does not change for the life of the server. The name is `clientInfo.name` lower-cased, with every character outside `a-z 0-9 . _ -` replaced by `-`, then `-mcp-client`, `-client`, `-code`, `-cli` and `-agent` removed from the end while one matches: `claude-code` gives `claude`, `codex-mcp-client` `codex`, `gemini-cli-mcp-client` `gemini`, `opencode` `opencode`.

When no client name was sent, or the result is not a valid agent name (3.2) or equals the board's `human`, every tool call returns an error result with the text `no agent name: start the server with "tackdown mcp --as NAME"`, and a resource read returns that text as an error. The inbox line, the inbox check and notifications start when both the name and the board are known; the channel capability and `instructions` are decided at start as in 4.3.

### 4.6 Skill

`tackdown mcp` serves the agent skill through the MCP Skills extension, `io.modelcontextprotocol/skills` (beta revision, defined against protocol 2026-07-28). `--no-skill` turns it off for the launch.

- Capability: `"extensions": {"io.modelcontextprotocol/skills": {}}` in the server capabilities (`directoryRead` is not declared). The MCP SDK 2.3 sends `extensions` only in the `server/discover` result (2026-07-28); it leaves the field out of an `initialize` result on 2024-11-05 to 2025-11-25.
- Resource: `skill://tackdown/SKILL.md`, name `tackdown`, MIME type `text/markdown`, `description` and `size` from the file, in `resources/list` after `tackdown://inbox`. `resources/read` returns the file as one text content; its UTF-8 encoding is the bytes `tackdown skill` prints.
- `skills/list` (params: optional `cursor`, ignored) returns `{"resultType": "complete", "skills": [<Skill>], "ttlMs": 300000, "cacheScope": "public"}`. `skills/get` with `{"uri": "skill://tackdown/SKILL.md"}` returns `{"resultType": "complete", "skill": <Skill>, "ttlMs": 300000, "cacheScope": "public"}`; any other `uri` returns error -32602. On a handshake-era connection the methods answer with `skills` or `skill` alone.
- `<Skill>` is `{"uri": "skill://tackdown/SKILL.md", "frontmatter": {"name": "tackdown", "description": "<as in SKILL.md>"}, "resources": [{"uri": "skill://tackdown/SKILL.md", "digest": "sha256:<64 hex>", "size": <bytes>}]}`, with digest and size computed over the bytes served.
- Published whether or not a board is found and whatever the identity. When the SDK lacks `Server.extensions` or `add_request_handler`, or the file cannot be read, nothing of the skill is registered and one line `tackdown: skill publishing off: <message>` goes to standard error; tools, the inbox line and notifications are unaffected.
