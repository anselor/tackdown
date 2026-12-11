# Changelog

## 0.2.0 (unreleased)

Compatibility: 0.2 reads boards written by 0.1.0, except that a name 0.2 does not accept (`all`, or longer than 40 characters) fails `tackdown check` and cannot receive inbox items. A board that 0.2 has written cannot be read by 0.1.0, so every tool that uses the board, including a running page server, must be upgraded together (`tackdown serve --stop`, then start it again).

New:

- `tackdown init` works without arguments. The name, prefix and agents have defaults, and `agents` may be empty.
- An agent that acts under a name not in `agents` is added to `board.md`. `board.md` no longer needs at least one agent.
- `tackdown check` warns about an agent with no assigned card, no notes and no inbox items, and about a card or `board.md` that has both the new and the former key (`assignee` and `owner`, `default_agent` and `default_owner`).
- `tackdown mcp` runs without `--as`. It takes the agent name from `TACKDOWN_AGENT`, or else from the harness's client name.
- A note, change or question written by the person that addresses nobody goes to the card's assignee, or else to the default agent (`default_agent`, else the first agent).
- `@mentions` accept agent names with digits and dots, such as `@gpt-5.1`.
- `tackdown watch` prints one line for each new inbox item until it is stopped.
- `tackdown mcp` serves the skill through the MCP Skills extension (`skill://tackdown/SKILL.md`). `--no-skill` turns this off.
- `status` with an identity begins with `You are <name>.` and `status --json` has the key `you`.

Fixed:

- On a board directory that cannot be written, the board lock no longer spins. Operations that only read proceed, and writes fail with one line.
- Control characters in inbox lines and card titles are printed as spaces in one-line text output.
- An `assignee` (or `owner`) value of `none`, in any case, reads as no assignee.

Changed (incompatible):

- Names: 1 to 40 characters from `a-z 0-9 . _ -`, starting with a letter or digit; `none` and `all` are reserved. 0.1.0 allowed names of any length starting with a letter, from `a-z 0-9 _ -`, and reserved only `none`. A 0.1.0 board with an agent or person named `all`, or a name longer than 40 characters, fails `tackdown check`, and inbox items for that name cannot be written.
- `tackdown mcp` starts the page server by default. A `board.md` without a `serve` key now means `serve: auto`; set `serve: off` to keep the 0.1.0 behaviour, or pass `--no-serve`. When a page server of another tackdown version is already running, `tackdown mcp` writes the version note of `tackdown serve` to standard error once.

- The card field `owner` is now `assignee` in card files, CLI flags, MCP tool parameters, `--json` output, the HTTP API, the page and the Python API (`Card.assignee`, and `assignee=` in `Board.list`, `add` and `edit`). Card files with `owner` are read and rewritten with `assignee`. The CLI still accepts `--owner`. `Card.owner` is a deprecated read-only property.
- Text output: rows print `assignee=` where they printed `owner=`, and change notes read `assignee <old> -> <new>`. The edit result line `You (<name>) are now the owner of <id>.` is now `<id> is now assigned to you (<name>).`
- `board.md`: `default_owner` is now `default_agent`. The old key is still read and is rewritten as `default_agent`.
- `tackdown init`: `--default-owner` is now `--default-agent`; `--default-owner` is still accepted. Every `init` option is optional.
- Python API: the field `BoardConfig.default_owner` is now `BoardConfig.default_agent`, and `init_board(default_owner=...)` is now `default_agent=`. The default agent (`default_agent`, else the first agent) is `BoardConfig.effective_default_agent`.
- `views.json`: the filter key `owner` is now `assignee`. Files with `owner` are read, and the key is written as `assignee` the next time the views are saved.
