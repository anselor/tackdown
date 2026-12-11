# tackdown

A local task board that you and your AI coding agents share. Cards are Markdown files in your repository; agents read and update them through a handful of tools; you watch and steer from a kanban page in your browser.

![The board, grouped by epic](https://raw.githubusercontent.com/anselor/tackdown/main/docs/img/board.png)

- **Local and git-friendly.** One Markdown file per card, in a `tackdown/` directory in your repository. No service, no account, readable diffs.
- **Made for agents.** Seven operations (`status`, `list`, `show`, `add`, `edit`, `note`, `ack`) as MCP tools and as shell commands. The text they return is short and regular, and is checked against small self-hosted models.
- **A page for you.** A board, a roadmap and an inbox at `http://127.0.0.1:8737/`. One page server shows every project you have registered.
- **A two-way inbox.** Agents ask you questions on a card; you answer on the page; the agent is told the next time it uses a tool.

![A tour of the page: board, card, pending actions, roadmap, inbox](https://raw.githubusercontent.com/anselor/tackdown/main/docs/img/tour.gif)

## Install

Python 3.11 or newer.

```
uv tool install "tackdown[mcp]"
```

or `pip install "tackdown[mcp]"`. The `mcp` extra is only needed for the MCP server; plain `tackdown` has no dependencies.

## Set up a project

In the project's repository:

```
tackdown init
```

This creates `tackdown/`, which you commit with the rest of the project. The board is named after the directory, card ids get a prefix derived from that name, and each agent is added to the board the first time it uses it. You are `user` unless you pass `--human NAME`; `tackdown init --help` lists the other options.

## Connect your agent

Register the MCP server once per harness. The server finds the project's board from the directory the agent runs in, so the same entry works for every project. The agent's name comes from the harness (`claude`, `codex`, `opencode`, ...); `tackdown mcp --as NAME` overrides it.

**Claude Code**

```
claude mcp add --scope user tackdown -- tackdown mcp
```

**Codex**

```
codex mcp add tackdown -- tackdown mcp
```

**opencode**

```
opencode mcp add --global tackdown -- tackdown mcp
```

Other harnesses, the JSON and TOML forms, and running without installing (`uvx`) are in [docs/mcp.md](https://github.com/anselor/tackdown/blob/main/docs/mcp.md).

**Skill.** The skill tells the agent when and how to use the board. `tackdown skill` prints it; save it where your harness looks for skills:

```
mkdir -p ~/.claude/skills/tackdown && tackdown skill > ~/.claude/skills/tackdown/SKILL.md   # Claude Code
mkdir -p ~/.agents/skills/tackdown && tackdown skill > ~/.agents/skills/tackdown/SKILL.md   # Codex, opencode, Gemini CLI, Cursor
```

`tackdown mcp` also serves the skill to harnesses that load skills from MCP servers (Claude Code from 2.1.331, in beta), so those need no copy. For a harness without skills, put the output of `tackdown guide` in its system prompt or instructions file. An agent can also use the board with no MCP server at all, by running the `tackdown` shell commands the skill describes.

## Open the board

```
tackdown serve --detach
```

starts the page server in the background and prints the project's address, `http://127.0.0.1:8737/p/<project>/`. `http://127.0.0.1:8737/` lists every registered project. Stop it with `tackdown serve --stop`.

The page also starts when an agent connects: `tackdown mcp` starts the page server by default. `serve: off` in `tackdown/board.md` or `tackdown mcp --no-serve` opts out.

## Work with the agent through the board

Talk to the agent as usual: "put the open bugs on the board", "pick up MP-12", "what is blocked?". It keeps the cards up to date as it works: it takes a card when it starts, leaves notes, and moves the card to verify or done.

On the page you can do three things to a card: change its priority, answer a question, and add a note.

1. When an agent needs a decision it asks on the card with `@user`. The card shows **needs you** and the Inbox tab counts it.
2. Open the card, type the answer and press **Queue answer**. Queue as many actions on as many cards as you like; they collect under **Pending**.
3. Press **Submit**. Everything is applied in one step.
4. The agent is told about new items on its next tool call, reads them with `status`, acts on them and acknowledges them.

A note on any card reaches the card's assignee, or the first agent that joined the board when the card has none; a note with `@claude` (or any agent's name) reaches that agent instead. An item is a report of what changed, not an order: the agent acts on it only when the text asks for something. `tackdown watch --as NAME` prints one line per new inbox item as it arrives, for an agent or script that runs it in the background.

## More

- [docs/cli.md](https://github.com/anselor/tackdown/blob/main/docs/cli.md): every operation and its arguments, identity, where the board is found, git auto-commit, `tackdown check`, a Claude Code hook.
- [docs/mcp.md](https://github.com/anselor/tackdown/blob/main/docs/mcp.md): MCP setup for other harnesses, settings in `board.md`, inbox notifications.
- [docs/page.md](https://github.com/anselor/tackdown/blob/main/docs/page.md): the page server, several projects and checkouts, views, grouping, card links, saved views in `views.json`.
- [docs/format.md](https://github.com/anselor/tackdown/blob/main/docs/format.md): the board file format.
- [docs/api.md](https://github.com/anselor/tackdown/blob/main/docs/api.md): JSON output, the HTTP API and the Python API.
- [evals/README.md](https://github.com/anselor/tackdown/blob/main/evals/README.md): the acceptance check with self-hosted models and its results.
- [docs/releasing.md](https://github.com/anselor/tackdown/blob/main/docs/releasing.md): how a release is published.
- [CHANGELOG.md](https://github.com/anselor/tackdown/blob/main/CHANGELOG.md): changes per version, and which versions can share a board.

tackdown does not sync with GitHub or GitLab issues, has no accounts or authentication (the page binds to localhost), does not merge boards that diverged on different branches, and has no estimates, sprints or custom fields. Tested on Linux; Windows and macOS are untested. The `tackboard` package on PyPI is a different, unrelated project.

## Development

```
uv sync
uv run pytest -q
```

`tools/demo-board.sh DIR` creates the example board shown above.

## License

MIT. See [LICENSE](https://github.com/anselor/tackdown/blob/main/LICENSE).
