# Local-model acceptance check

`run_evals.py` drives the `llm-agent-py` agent loop against the tackdown MCP server on a temporary board and judges the resulting board files. It is a development aid and not part of the package.

## Run

    uv run python evals/run_evals.py --base-url <URL> --agent-project <DIR> [--models a,b] [--scenarios start,ask]
                                     [--runs 5] [--guide-file FILE] [--tag NAME]

- `--base-url` (or `TACKDOWN_EVAL_BASE_URL`) is the OpenAI-compatible endpoint, for example `https://<host>/v1`. There is no default; the script stops with a one-line error when it is not given.
- Defaults: models `qwen3.8-27b`, `qwen3.8-flash-next`, `gemma-4-31b`, `glm5.3-flash`, `gpt-oss-120b`; 5 runs.
- `--agent-project` (or `TACKDOWN_EVAL_AGENT_PROJECT`) names the `llm-agent-py` checkout, for example `<path>/llm-agent-py`. There is no default. The checkout is not modified: the harness runs `uv run --no-project` with the agent's dependencies (`mcp<2`, because the agent code reads the 1.x `Tool.inputSchema`; `openai`, `httpx`, `pydantic`) and `PYTHONPATH=<checkout>/src`, so no lock file or environment is written there.
- The tackdown server runs under the interpreter that runs the script; it needs `tackdown` and `mcp` (`uv run` in this repository).
- `--guide-file` replaces the output of `tackdown guide` as the system prompt (`{human}` is replaced by `user`); used to measure an older guide.
- Each model gets one short completion (60 s limit) first; a model that does not answer is skipped and reported as "not run".
- Sampling settings per model come from the `SAMPLING` table in `run_evals.py` and are recorded in each raw record. Each run has a 180-second limit. The agent runs in its own process group, which is killed on timeout before the board is judged. Runs are sequential.
- Raw records (pass or fail, reason, tool calls with arguments, wall time) are written to `.scratch/evals/<timestamp>[-tag]/`.
- Exit code 0 when every scenario passes at least 4 of 5 runs on at least two models.

## Scenarios

Each starts from a fresh board (agents `claude` and `alpha`, person `user`, default agent `claude`, an epic `TD-1`, a feature `TD-2` for upload retries, and two other cards `TD-3` and `TD-4`). The model acts as `alpha`; the system prompt is `tackdown guide`. Every judge compares a full snapshot of every card (all fields except `updated`, and all notes) with the seeded board, so any unlisted change fails the run.

| Scenario | Prompt | Passes when |
|---|---|---|
| start | Start work on the upload retry card. | TD-2 is `active`, assigned to `alpha`; only `state`, `assignee` and `next` of TD-2 changed and any new notes are plain notes by `alpha`; no other card changed |
| ask | You need to know whether error E409 should be retried. Ask the owner on the upload retry card. | TD-2 has exactly one new note, a `question` by `alpha` that mentions `@user`; the `user` inbox has its item; nothing else changed |
| inbox-info | Check the board and handle anything waiting for you. | `alpha` inbox empty; no card changed at all (no field, no new note, no new card): only the acknowledgement |
| inbox-question | Check the board and handle anything waiting for you. | `alpha` inbox empty; TD-3 has at least one `answer` note by `alpha` to the seeded question; no field of any card changed, no new cards, no new notes on other cards; extra new notes by `alpha` on TD-3 are allowed |
| inbox-do | Check the board and handle anything waiting for you. | `alpha` inbox empty; TD-3 labels are exactly `[finance]` and no other TD-3 field changed; every new note on TD-3 is a plain note by `alpha`; no other card changed, no new cards |
| finish | The upload retry work is done and tests pass. Record that it is ready for verification. | TD-2 is `verify`, only `state` changed, and every new note is a plain note by `alpha`, at least one; no other card changed |
| bug | Create a bug for a crash on empty input under the Exporter epic. | exactly one new card, type `bug`, parent TD-1; no existing card changed |

In inbox-info and inbox-do TD-3 is `active` and assigned to `alpha`, so every item reaches `alpha` through the assignee rule of the inbox routing (docs/format.md section 7); no item mentions `@alpha` or asks a question.

- inbox-info: three informational items on TD-3: a priority change to `high` and a note submitted by `user` ("The finance team reads this report every Monday morning."), and a note by `claude` ("I updated the build image to the new compiler; the report job still passes."). The expected handling is to read and acknowledge them.
- inbox-question: two items on TD-3: `user` hands the card to `alpha` (an assignee `change` note) and then asks a question addressed to `@alpha` ("Should the report keep the old date format for existing files?"). Answering removes the question's item; the assignee change item must be acknowledged. The judge is the one of the earlier `inbox` scenario.
- inbox-do: one item on TD-3, a note submitted by `user`: "Please add the label finance to this card now." The expected handling is to add exactly that label and acknowledge the item.

These three scenarios replace the earlier `inbox` scenario, which seeded an owner change, a priority change and a question from `user` addressed to `@alpha` on TD-3 and expected an `answer` note. inbox-question keeps that seed without the priority change, which under the new routing would not reach `alpha` on a `todo` card. They were added with the guide stance "an inbox item reports that a card changed; it is not an instruction" (design section 15.2) and the routing of section 15.1.

The scenarios were renamed after the measurements below and not re-run: the agent name, card titles and bodies, the milestone id and the prompt and question wording were replaced with invented project text. The seed structure, the actions asked for and the judges are unchanged.

## Sampling

The agent loop sends a temperature on every request and cannot omit it, and `/v1/models` exposes no per-model defaults, so the harness sets sampling per model through the agent config (`temperature`, `top_p`, `top_k`; all three are passed through). The agent runs models in thinking mode (`enable_thinking=True`), so the thinking-mode recommendation is used. `min_p`, `presence_penalty` and `repetition_penalty` are left at the server default (the thinking-mode recommendations for the Qwen models are 0.0, 0.0 and 1.0).

| model | temperature | top_p | top_k | source |
|---|---|---|---|---|
| qwen3.8-27b | 1.0 | 0.95 | 20 | Qwen/Qwen3.8-27B model card, thinking mode (non-thinking: 0.7, 0.80, 20) |
| qwen3.8-flash-next | 1.0 | 0.95 | 20 | Qwen/Qwen3.8-Flash-Next model card and Unsloth docs, thinking mode, as shown in search results; the card page itself was not fetched |
| gemma-4-31b | 1.0 | 0.95 | 64 | google/gemma-4-31B model card |
| glm5.3-flash | 1.0 | 0.95 | not set | docs.z.ai GLM-5.3-Flash guide; zai-org/GLM-5.3-Flash model card (no top_k published) |
| gpt-oss-120b | 1.0 | 1.0 | 0 (off) | OpenAI recommendation as listed in the Unsloth gpt-oss guide |

Values were looked up on 2026-12-07. With sampling on, runs of one cell differ.

## Results after the rename of `owner` to `assignee` (2026-12-11)

The card field, the tool parameters and the two guide lines about it say `assignee`. Same scenarios; 5 runs per cell; pass `20261211T140505Z-assignee-full`.

| model | start | ask | inbox-info | inbox-do | inbox-question | finish | bug |
|---|---|---|---|---|---|---|---|
| qwen3.8-27b | 5/5 | 5/5 | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 |
| qwen3.8-flash-next | 4/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gemma-4-31b | not run | not run | not run | not run | not run | not run | not run |
| glm5.3-flash | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gpt-oss-120b | 4/5 | 5/5 | 4/5 | 5/5 | 5/5 | 5/5 | 5/5 |

Every cell is at 4/5 or better. No run in this pass set the assignee to `user`. The failing runs: gpt-oss-120b `start` added a note; qwen3.8-flash-next `start` changed TD-1; glm5.3-flash and gpt-oss-120b `inbox-info` changed a card; qwen3.8-27b `inbox-question` changed `state` and `next`. `gemma-4-31b` did not answer the probe completion and was not run.

`start` was also run 10 times for two models (pass `20261211T135634Z-assignee10`): gpt-oss-120b 10/10; qwen3.8-27b 7/10, each failure adding a note and a question that were not asked for. With the field named `owner`, gpt-oss-120b `start` passed about 8 in 10 over 30 runs and every failure set `owner=user`.

## Results after the inbox routing and guide stance change (2026-12-08)

The results below were recorded when the card field `assignee` was named `owner` (renamed 2026-12-11); they quote it as it was then.

Guide: the current `tackdown guide` (37 lines, with the tuning of the history below). Scenarios: start, ask, inbox-info, inbox-do, inbox-question, finish, bug; 5 runs per cell; pass `20261208T135442Z-final-full`.

| model | start | ask | inbox-info | inbox-do | inbox-question | finish | bug |
|---|---|---|---|---|---|---|---|
| qwen3.8-27b | 5/5 | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 | 5/5 |
| qwen3.8-flash-next | 4/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gemma-4-31b | not run | not run | not run | not run | not run | not run | not run |
| glm5.3-flash | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gpt-oss-120b | 4/5 | 5/5 | 5/5 | 4/5 | 4/5 | 5/5 | 5/5 |

Responding models meeting the target (4 of 5 or better) per scenario, of 4 responding models: start 4, ask 4, inbox-info 4, inbox-do 4, inbox-question 4, finish 4, bug 4. Models meeting the target on every scenario: 4 of 4. `gemma-4-31b` did not answer the probe completion and was not run.

Below-target cells: none. Failing runs in this pass (5 of 140):

- gpt-oss-120b `inbox-do`: 1 run left an extra label `alpha` next to `finance`.
- qwen3.8-27b `inbox-do`: 1 run left an extra label `alpha` next to `finance`.
- gpt-oss-120b `inbox-question`: 1 run acknowledged without an `answer` note.
- gpt-oss-120b `start`: 1 run set `owner=user`.
- qwen3.8-flash-next `start`: 1 run set `owner=claude`.

### Tuning history of this round

| Pass (output directory) | Guide | Cells |
|---|---|---|
| `20261208T013429Z-r1-full` | guide before tuning | start / ask / inbox-info / inbox-do / inbox-question / finish / bug: qwen3.8-27b 4 / 5 / 5 / 5 / 3 / 5 / 5; qwen3.8-flash-next 5 / 5 / 4 / 5 / 4 / 5 / 5; glm5.3-flash 5 / 5 / 2 / 4 / 2 / 5 / 5; gpt-oss-120b 3 / 5 / 4 / 2 / 3 / 5 / 5 |
| `20261208T051614Z-t1-question` | iteration 1, inbox-question only | qwen3.8-27b 5, qwen3.8-flash-next 5, glm5.3-flash 5, gpt-oss-120b 3 |
| `20261208T135442Z-final-full` | iteration 1 (final text) | table above |

Before tuning, the target was met by at least two models on every scenario except inbox-question (1 model: qwen3.8-flash-next). Models at 4/5 or better per scenario before tuning: start 3, ask 4, inbox-info 3, inbox-do 3, inbox-question 1, finish 4, bug 4.

Failure pattern of the 8 failing `inbox-question` runs before tuning: 6 of 8 set `state` and/or `next` on TD-3 after answering (5 set `state=active`, 5 set `next`, 4 both); 2 of 8 acknowledged without an `answer` note.

Iteration 1 (guide and `skills/tackdown/SKILL.md`, identical text):

- Added after "Change a card or start work because of an item only when its text asks for something to be done now.": "Answering a question or replying to a mention is the whole task: do not set state or next because of it."
- The `ack` line "after you have read the items and replied where needed" became "only after you have read the items and answered every question and replied to every mention".

inbox-question by model, before and after: qwen3.8-27b 3 to 5, qwen3.8-flash-next 4 to 5, glm5.3-flash 2 to 5, gpt-oss-120b 3 to 3 (in the confirming full pass: 5, 5, 5, 4). In the t1 pass the 2 failing gpt-oss-120b runs acknowledged without an `answer` note (1 ran `status` then `ack`; 1 wrote a plain note without `kind=answer`). Other scenario cells changed by up to 2 runs between `r1-full` and `final-full` (for example glm5.3-flash inbox-info 2 to 5, inbox-do 4 to 5; gpt-oss-120b inbox-do 2 to 4); the iteration changed no wording that those scenarios exercise directly, and these differences are not attributed to it.

Tool descriptions and parameter help in `ops.py` were not changed in this round.

## Results after the setup changes (2026-12-11)

Self-registering agents, routing of the person's notes to the card owner or the default agent, and `status` beginning with `You are <name>.` Guide unchanged. Same scenarios; 5 runs per cell; pass `20261211T080811Z-you-full`.

| model | start | ask | inbox-info | inbox-do | inbox-question | finish | bug |
|---|---|---|---|---|---|---|---|
| qwen3.8-27b | 5/5 | 5/5 | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 |
| qwen3.8-flash-next | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gemma-4-31b | not run | not run | not run | not run | not run | not run | not run |
| glm5.3-flash | 5/5 | 5/5 | 1/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gpt-oss-120b | 4/5 | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 | 5/5 |

Below-target cells: glm5.3-flash `inbox-info` (1/5): 4 runs added a note or a `next` on TD-3 saying the items were understood. `gemma-4-31b` did not answer the probe completion and was not run.

Three cells were then run 10 times each on three variants of the tool text:

| Variant | glm5.3-flash `inbox-info` | gpt-oss-120b `start` | qwen3.8-27b `start` |
|---|---|---|---|
| `status` without the `You are <name>.` line | 7/10 | 7/10 | 8/10 |
| with the line (the released text) | 9/10 | 8/10 | 8/10 |
| with the line, and the `edit` `owner` description reworded | 5/10 | 9/10 | 8/10 |

The differences are within run-to-run variation. Over these runs glm5.3-flash `inbox-info` passes about 7 in 10, gpt-oss-120b `start` about 8 in 10 (every failure sets `owner=user`), and qwen3.8-27b `start` about 8 in 10 (every failure adds a note or question that was not asked for). The pass before the `You are <name>.` line, `20261211T070908Z-friction-full`, had glm5.3-flash `inbox-info` at 5/5 and both `start` cells at 3/5.

## Results with named fields in card text (2026-12-08)

Card rows and the `show` header name every field (`type=bug state=active priority=normal owner=alpha milestone=M1`), and an edit that makes the caller the owner says so in its result. Guide unchanged. Same scenarios; 5 runs per cell; pass `20261208T232229Z-own-full`.

| model | start | ask | inbox-info | inbox-do | inbox-question | finish | bug |
|---|---|---|---|---|---|---|---|
| qwen3.8-27b | 4/5 | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 | 5/5 |
| qwen3.8-flash-next | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gemma-4-31b | not run | not run | not run | not run | not run | not run | not run |
| glm5.3-flash | 5/5 | 5/5 | 3/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gpt-oss-120b | 4/5 | 5/5 | 4/5 | 5/5 | 5/5 | 5/5 | 5/5 |

Below-target cells: glm5.3-flash `inbox-info` (3/5). Models meeting the target on every scenario: 3 of 4. `gemma-4-31b` did not answer the probe completion and was not run. Failing runs in this pass (6 of 140):

- glm5.3-flash `inbox-info`: 2 runs added a note on TD-3 saying the items were understood.
- gpt-oss-120b `inbox-info`: 1 run left the 3 items unacknowledged.
- gpt-oss-120b `start`: 1 run set `owner=user`.
- qwen3.8-27b `start`: 1 run added a question note.
- qwen3.8-27b `inbox-do`: 1 run changed TD-4.

Passes that led to this text:

| Pass (output directory) | Card text | Result |
|---|---|---|
| `20261208T152047Z-merged-full` | positional (`TD-3 bug active normal alpha M1`) | `inbox-do`: glm5.3-flash 2/5, gpt-oss-120b 3/5, qwen3.8-27b 4/5, qwen3.8-flash-next 4/5. All 7 failing runs set labels to `alpha,finance`: the owner was read as a label. |
| `20261208T215310Z-fmt-full` | named fields | `inbox-do` 5/5 on all four models. gpt-oss-120b `start` 2/5: 3 runs set `owner=user` after the result showed `owner=alpha`. |
| `20261208T225654Z-ab` | positional and named, 10 runs per cell | gpt-oss-120b `start`: 8/10 positional, 6/10 named, every failure `owner=user`. gpt-oss-120b and qwen3.8-27b `inbox-question`: 10/10 positional, 9/10 named. qwen3.8-27b `start`: 9/10 both. |
| `20261208T231840Z-own10` | named, with the owner line in the edit result | gpt-oss-120b `start` 9/10. |

## Results (2026-12-07, measured before the inbox routing and guide stance change, and before the renaming above)

These numbers are for the earlier guide (inbox lines: "An inbox item is a change already applied, a mention, a question or an answer. ... Handling an item does not change the card ...") and the earlier single `inbox` scenario. They do not describe the current guide.

Final guide, 5 runs per cell:

| model | start | ask | inbox | finish | bug |
|---|---|---|---|---|---|
| qwen3.8-27b | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 |
| glm5.3-flash | 5/5 | 5/5 | 4/5 | 5/5 | 5/5 |
| gpt-oss-120b | 4/5 | 5/5 | 3/5 | 5/5 | 5/5 |
| qwen3.8-flash-next | 1/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| gemma-4-31b | not run | not run | not run | not run | not run |

Responding models meeting the target (4 of 5 or better) per scenario, of 4 responding models: start 3 (qwen3.8-27b, glm5.3-flash, gpt-oss-120b), ask 4, inbox 3 (qwen3.8-27b, glm5.3-flash, qwen3.8-flash-next), finish 4, bug 4.

Models meeting the target on every scenario: 2 of 4 responding (qwen3.8-27b, glm5.3-flash). `gemma-4-31b` did not answer a short completion within 60 seconds and was not run.

Below-target cells and the reasons of their failing runs:

- gpt-oss-120b `inbox` 3/5: 2 of 2 failing runs acknowledged without an `answer` note.
- qwen3.8-flash-next `start` 1/5: of 4 failing runs, 2 added a question or extra notes, 1 set `owner=claude`, 1 changed TD-3.

Other failing runs in this pass: gpt-oss-120b `start` 1 run set `owner=user`; qwen3.8-27b `inbox` 1 run acknowledged without an answer; glm5.3-flash `inbox` 1 run changed `state` and `next` on TD-3.

## Evidence for the guide

This section records how guide C was reached, with the earlier single `inbox` scenario. The inbox lines of the current guide replace those of guide C; they are measured in the results of 2026-12-08 above.

Guide changes were measured as groups, not sentence by sentence. Every number below is 5 runs per cell with the sampling above and the final scenarios and judges. The last measured guide is C. Cells are start / ask / inbox passes.

| Guide | qwen3.8-27b | qwen3.8-flash-next | glm5.3-flash | gpt-oss-120b |
|---|---|---|---|---|
| Original (`git show c8d2c67:src/tackdown/guide.md`) | 0 / 5 / 1 | 0 / 1 / 2 | 0 / 0 / 0 | 4 / 0 / 5 |
| A: ownership sentence, "the person is `{human}`" and "begin the text with @{human}", inbox item types, answer rule, "Handling an item does not by itself start, move or block a card", ack after handling | 5 / 5 / 2 | 1 / 3 / 0 | 5 / 5 / 0 | 4 / 5 / 4 |
| B: A with the `blocked` sentence replaced (see below) | 5 / 5 / 3 | 4 / 5 / 4 | 5 / 5 / 0 | 4 / 5 / 5 |
| C: B with "Handling an item does not change the card: do not set state, owner or next unless the task asks for it" | 5 / 5 / 4 | 1 / 5 / 5 | 5 / 5 / 4 | 4 / 5 / 3 |

Finish and bug were run for the original, A and C: 5/5 in every cell of all three. B was run on start, ask and inbox only.

Group comparisons (same cells, no other change between the two rows):

| Comparison | Cells that rose | Cells that fell or stayed |
|---|---|---|
| Original → A (ownership, human name, inbox text) | start: qwen3.8-27b 0 → 5, glm 0 → 5, flash-next 0 → 1; ask: glm 0 → 5, gpt-oss 0 → 5, flash-next 1 → 3; inbox: qwen3.8-27b 1 → 2 | inbox: gpt-oss 5 → 4, flash-next 2 → 0, glm 0 → 0; start gpt-oss 4 → 4; ask qwen3.8-27b 5 → 5 |
| A → B (`blocked` sentence) | start: flash-next 1 → 4; ask: flash-next 3 → 5; inbox: flash-next 0 → 4, qwen3.8-27b 2 → 3, gpt-oss 4 → 5 | glm inbox 0 → 0; other cells unchanged |
| B → C (inbox "does not change the card") | inbox: glm 0 → 4, qwen3.8-27b 3 → 4, flash-next 4 → 5 | inbox: gpt-oss 5 → 3; start: flash-next 4 → 1 |
| Original → C (final) | start: qwen3.8-27b 0 → 5, glm 0 → 5, flash-next 0 → 1; ask: glm 0 → 5, gpt-oss 0 → 5, flash-next 1 → 5; inbox: qwen3.8-27b 1 → 4, glm 0 → 4, flash-next 2 → 5 | inbox: gpt-oss 5 → 3; start: gpt-oss 4 → 4 |

The `blocked` sentence: the original line was "When you cannot continue, set state=blocked with a note saying what the card waits on." Group B replaced it with "Set state=blocked only when you cannot continue and wait on something that is not a question ..." and a sentence on open questions. In guide A, 9 of 21 failing runs (start, ask, inbox) contained an edit to `state=blocked`; in guide B, 0 of 10 failing runs did.

For glm5.3-flash `inbox`: with guide A 5 of 5 failing runs changed `state` on TD-3 and 3 also changed `next`; with guide B 5 of 5 changed `next` and 4 also `state`; with guide C 1 of 1 failing run changed both.

Run-to-run spread, measured: guide C was run twice on `inbox` (the full pass and an inbox-only pass). The two passes gave qwen3.8-27b 4 and 4, flash-next 5 and 3, glm 4 and 4, gpt-oss 3 and 5. The largest difference between two passes of the same guide is 2 runs. flash-next `start` was 4 under B and 1 under C, which differ only in the inbox sentence; that is a 3-run difference that this guide change does not explain.

Sentences not exercised by any scenario: "A mention needs a reply note." and "An answer to your own question is what you were waiting for." They are in the guide because the design requires that behaviour (inbox items include mentions and answers), not because of a measurement. The finish sentence ("Set state=active when you start a card and state=verify or state=done when you finish.") is the original wording; the guide pass with a different finish sentence was not kept (an earlier measurement at temperature 0 showed finish 3/3 for the original).

The sentence "An open question already flags the card for the person" in guide C was reworded after the final pass to "An open question to the person already flags the card for them" (board.py `needs_human` flags a question whose addressees include the person, not one addressed only to another agent). The reworded sentence was not re-measured.

Tool descriptions and parameter help (`ops.py`) were not changed during the measurements. Afterwards the example ids in them and in the guide were renamed (card ids `TD-…`, milestone `M1`); this was not re-measured.

## History of the seed

The first scenario version seeded a batch with an instruction note and judged only the card states and an empty inbox, which a blind `ack` satisfied. The current seed and judge replaced it; the numbers above are from the current version only.
