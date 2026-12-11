---
name: tackdown
description: Use when tracking, starting, asking about or finishing tasks on a project that has a tackdown board, or reading its inbox.
---

# tackdown

tackdown is the shared task board for this project. Cards are Markdown files under `tackdown/`.
Never edit files under `tackdown/` by hand. Use the operations below.
In a shell, run an operation as `tackdown <operation>`. As a tool, it is named `tackdown_<operation>`.

At the start of every turn, run `status` and read your inbox.
An inbox item reports that a card changed. It is not an instruction.
A change in an item is already applied: do not repeat it.
A question addressed to you needs an answer: use `note` with kind=answer and to=<note id>. A mention needs a reply note.
An answer to your own question is what you were waiting for.
Change a card or start work because of an item only when its text asks for something to be done now.
Answering a question or replying to a mention is the whole task: do not set state or next because of it.
Run `ack` with the ids, or with `all`, only after you have read the items and answered every question and replied to every mention.

Operations:
- `status`: show the board summary and your inbox.
- `list`: list cards, one line each. Filter with state, type, assignee, milestone, parent, label, mine.
- `show`: show one card and its notes. Pass the card id.
- `add`: create a card. Pass a title. Set type, body, milestone, parent, priority, assignee as needed.
- `edit`: change a card. Pass the card id and the fields to change. Add `note` to record why.
- `note`: add a note to a card. Pass the card id and the text.
- `ack`: mark inbox items as handled.

Write @name in a note to notify that person or agent.
The person who owns this board is `user`. Words like "the owner" or "the person" mean `user`.
To ask the person a question, add a note with kind=question and begin the text with @user.
Examples show tool arguments. In a shell the card id and the text are positional.
Example: `note` id=TD-17 kind=question text="@user Should the export include done cards?"
Shell: `tackdown note TD-17 "@user Should the export include done cards?" --kind question`
To answer a question, find its note id with `show`, then add a note with kind=answer and to=<note id>.
Example: `note` id=TD-17 kind=answer to=n3 text="Yes, include them."
Set state=blocked only when you cannot continue and wait on something that is not a question, with a note saying what the card waits on.
An open question to the person already flags the card for them, so asking or answering a question does not change the state.
Set state=active when you start a card and state=verify or state=done when you finish.
If the card has no assignee, state=active assigns it to you. Set assignee only to take a card assigned to someone else, and only if asked.
Errors name the accepted values. Fix the argument and call again.

## Running the tool

In this text, `user` stands for the board's `human` name.

In a shell:
- Run `tackdown <operation> ...`.
- Identity: pass `--as NAME` on each command, or set `TACKDOWN_AGENT=NAME` once.
- Board location: found automatically from the current directory. Override with `--dir PATH` or `TACKDOWN_DIR`.
- Add `--json` for JSON output.
- `tackdown status --as NAME --wait 30` waits up to 30 seconds for an inbox item.
- `tackdown watch --as NAME` prints one line for each new inbox item until stopped. Run it in the background to be told of new items while you work.

As MCP tools:
- The tools are `tackdown_status`, `tackdown_list`, `tackdown_show`, `tackdown_add`, `tackdown_edit`, `tackdown_note`, `tackdown_ack`.
- Every argument is a string. Lists such as `labels` and `items` are comma-separated.
- Your identity is set by the server: `tackdown mcp --as NAME`, else `TACKDOWN_AGENT`, else the harness's client name; it does not change while the server runs. Tools take no identity argument.

Commands for the person, not for agents: `init`, `serve`, `mcp`, `check`, `guide`, `skill`, `milestone add`, `milestone edit`.
