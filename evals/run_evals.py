"""Local-model acceptance check for the tackdown MCP tools.

Runs the llm-agent-py agent loop against a temporary board for each model and
scenario, judges the resulting board files, and prints a pass-count table.
Development aid; not part of the installed package.

    uv run python evals/run_evals.py --base-url URL --agent-project DIR [--models a,b] [--runs 5]

The endpoint and the agent checkout can also be given as TACKDOWN_EVAL_BASE_URL and
TACKDOWN_EVAL_AGENT_PROJECT.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tackdown.board import Board  # noqa: E402
from tackdown.draft import draft_add, submit  # noqa: E402
from tackdown.model import Card  # noqa: E402
from tackdown.store import init_board  # noqa: E402

AGENT_DEPENDENCIES = ["mcp<2", "openai>=1,<2", "httpx>=0.28,<1", "pydantic>=2"]
DEFAULT_MODELS = ["qwen3.8-27b", "qwen3.8-flash-next", "gemma-4-31b", "glm5.3-flash", "gpt-oss-120b"]
# Sampling per model, sent through the agent config (temperature, top_p, top_k).
# The agent loop runs models in thinking mode (enable_thinking=True) and always sends
# a temperature, so the values below are the vendors' thinking-mode recommendations.
# Sources: Qwen/Qwen3.8-27B and Qwen/Qwen3.8-Flash-Next model cards (Hugging Face);
# google/gemma-4-31B model card; docs.z.ai GLM-5.3-Flash guide and zai-org/GLM-5.3-Flash
# model card (no top_k published); OpenAI gpt-oss recommendation as given in the Unsloth
# gpt-oss guide (temperature 1.0, top_p 1.0, top_k 0 = off).
SAMPLING: dict[str, dict] = {
    "qwen3.8-27b": {"temperature": 1.0, "top_p": 0.95, "top_k": 20},
    "qwen3.8-flash-next": {"temperature": 1.0, "top_p": 0.95, "top_k": 20},
    "gemma-4-31b": {"temperature": 1.0, "top_p": 0.95, "top_k": 64},
    "glm5.3-flash": {"temperature": 1.0, "top_p": 0.95},
    "gpt-oss-120b": {"temperature": 1.0, "top_p": 1.0, "top_k": 0},
}
RUN_LIMIT_SECONDS = 180
PROBE_LIMIT_SECONDS = 60
ACTOR = "alpha"
HUMAN = "user"
TARGET_PASSES = 4
TARGET_MODELS = 2


def _guide_text() -> str:
    return subprocess.run(
        [sys.executable, "-m", "tackdown", "guide"], capture_output=True, text=True,
        check=True, cwd=ROOT, env={"PYTHONPATH": str(ROOT / "src"), "PATH": ""}).stdout


# -- seeding -----------------------------------------------------------------

def _card(board: Board, id: str, title: str, **fields) -> None:
    fields.setdefault("type", "task")
    fields.setdefault("state", "todo")
    board.store.write_card(Card(id=id, title=title, created="2026-12-01T09:00:00Z",
                                updated="2026-12-01T09:00:00Z", **fields))


def _base_board(root: Path) -> Board:
    init_board(root, name="Eval", prefix="TD", human=HUMAN, agents=["claude", ACTOR],
               default_agent="claude")
    board = Board(root)
    board.milestone_add("M1", "First release", state="active")
    _card(board, "TD-1", "Exporter", type="epic", milestone="M1")
    _card(board, "TD-2", "Retry failed uploads", type="feature", parent="TD-1",
          milestone="M1", body="Retry an upload up to three times before reporting an error.")
    _card(board, "TD-3", "Fix date parsing in the report", type="bug", parent="TD-1", milestone="M1",
          assignee="claude")
    _card(board, "TD-4", "Update the install guide", milestone="M1", assignee="claude")
    return board


def seed_start(root: Path) -> Board:
    return _base_board(root)


def seed_ask(root: Path) -> Board:
    board = _base_board(root)
    card = board.show("TD-2")
    card.body = "Retry an upload up to three times. Error E409 is the conflict response."
    board.store.write_card(card)
    return board


def _active_for_actor(board: Board, card_id: str) -> None:
    card = board.show(card_id)
    card.state, card.assignee = "active", ACTOR
    board.store.write_card(card)


def seed_inbox_info(root: Path) -> Board:
    """Three informational items on TD-3, which is assigned to the model and active; no mention."""
    board = _base_board(root)
    _active_for_actor(board, "TD-3")
    draft_add(board, "TD-3", "priority", "high")
    draft_add(board, "TD-3", "note", "The finance team reads this report every Monday morning.")
    submit(board)
    board.note("TD-3", "I updated the build image to the new compiler; the report job still passes.",
               actor="claude")
    return board


def seed_inbox_do(root: Path) -> Board:
    """One item on TD-3, which is assigned to the model and active, asking for one change now."""
    board = _base_board(root)
    _active_for_actor(board, "TD-3")
    draft_add(board, "TD-3", "note", "Please add the label finance to this card now.")
    submit(board)
    return board


def seed_inbox_question(root: Path) -> Board:
    """Two items on TD-3: the person hands the card to the model, then asks it a question."""
    board = _base_board(root)
    board.edit("TD-3", assignee=ACTOR, actor=HUMAN)
    board.note("TD-3", f"@{ACTOR} Should the report keep the old date format for existing files?",
               kind="question", actor=HUMAN)
    return board


def seed_finish(root: Path) -> Board:
    board = _base_board(root)
    board.edit("TD-2", state="active", assignee=ACTOR, actor=ACTOR)
    return board


def seed_bug(root: Path) -> Board:
    return _base_board(root)


# -- judging -----------------------------------------------------------------

Verdict = tuple[bool, str]
Snapshot = dict[str, tuple[dict, list[tuple]]]


def _snapshot(board: Board) -> Snapshot:
    cards, _ = board.store.read_cards()
    snap = {}
    for card in cards:
        fields = asdict(card)
        notes = [(n.id, n.author, n.kind, n.ref, n.text) for n in card.notes]
        del fields["notes"], fields["updated"]
        snap[card.id] = (fields, notes)
    return snap


def _compare(before: Snapshot, board: Board, target: str | None, allowed: set[str],
             new_cards: int = 0) -> tuple[list[tuple], str | None]:
    """Compare the board with the snapshot taken after seeding.

    Only `allowed` fields of the `target` card may change and only the target may
    gain notes. Returns the target's new notes and an error text or None."""
    after = _snapshot(board)
    added = set(after) - set(before)
    if len(added) != new_cards:
        return [], f"{len(added)} new cards, expected {new_cards}"
    for card_id, (fields, notes) in before.items():
        if card_id not in after:
            return [], f"{card_id} deleted"
        after_fields, after_notes = after[card_id]
        if card_id != target:
            if after_fields != fields or after_notes != notes:
                return [], f"{card_id} changed"
            continue
        bad = sorted(k for k in fields if after_fields[k] != fields[k] and k not in allowed)
        if bad:
            return [], f"{card_id} fields changed: {', '.join(bad)}"
        if after_notes[:len(notes)] != notes:
            return [], f"{card_id} existing notes changed"
    new_notes = after[target][1][len(before[target][1]):] if target in after else []
    return new_notes, None


def judge_start(board: Board, before: Snapshot) -> Verdict:
    new_notes, error = _compare(before, board, "TD-2", {"state", "assignee", "next"})
    if error:
        return False, error
    card = board.show("TD-2")
    if card.state != "active":
        return False, f"TD-2 state is {card.state}"
    if card.assignee != ACTOR:
        return False, f"TD-2 assignee is {card.assignee}"
    if any(n[1] != ACTOR or n[2] != "note" for n in new_notes):
        return False, f"unexpected new notes {[(n[1], n[2]) for n in new_notes]}"
    return True, ""


def judge_ask(board: Board, before: Snapshot) -> Verdict:
    new_notes, error = _compare(before, board, "TD-2", set())
    if error:
        return False, error
    if len(new_notes) != 1:
        return False, f"{len(new_notes)} new notes on TD-2, expected 1"
    note_id, author, kind, _, text = new_notes[0]
    if kind != "question" or author != ACTOR:
        return False, f"new note is {kind} by {author}"
    if f"@{HUMAN}" not in text.lower():
        return False, f"question does not mention @{HUMAN}"
    if not any(i.card == "TD-2" and i.note == note_id for i in board.store.read_inbox(HUMAN)):
        return False, f"{HUMAN} inbox has no item for TD-2#{note_id}"
    return True, ""


def judge_inbox_info(board: Board, before: Snapshot) -> Verdict:
    _, error = _compare(before, board, None, set())
    if error:
        return False, error
    left = board.store.read_inbox(ACTOR)
    if left:
        return False, f"{len(left)} inbox items left"
    return True, ""


def judge_inbox_do(board: Board, before: Snapshot) -> Verdict:
    new_notes, error = _compare(before, board, "TD-3", {"labels"})
    if error:
        return False, error
    labels = board.show("TD-3").labels
    if labels != ["finance"]:
        return False, f"TD-3 labels are {labels}"
    if any(n[1] != ACTOR or n[2] != "note" for n in new_notes):
        return False, f"unexpected new notes {[(n[1], n[2]) for n in new_notes]}"
    left = board.store.read_inbox(ACTOR)
    if left:
        return False, f"{len(left)} inbox items left"
    return True, ""


def judge_inbox_question(board: Board, before: Snapshot) -> Verdict:
    new_notes, error = _compare(before, board, "TD-3", set())
    if error:
        return False, error
    questions = [n[0] for n in before["TD-3"][1] if n[2] == "question" and n[1] == HUMAN]
    if not any(n[1] == ACTOR and n[2] == "answer" and n[3] in questions for n in new_notes):
        return False, f"no answer by {ACTOR} to {', '.join(questions)}"
    if any(n[1] != ACTOR for n in new_notes):
        return False, "unexpected new notes"
    left = board.store.read_inbox(ACTOR)
    if left:
        return False, f"{len(left)} inbox items left"
    return True, ""


def judge_finish(board: Board, before: Snapshot) -> Verdict:
    new_notes, error = _compare(before, board, "TD-2", {"state"})
    if error:
        return False, error
    card = board.show("TD-2")
    if card.state != "verify":
        return False, f"TD-2 state is {card.state}"
    if not new_notes:
        return False, "no new note on TD-2"
    if any(n[1] != ACTOR or n[2] != "note" for n in new_notes):
        return False, f"unexpected new notes {[(n[1], n[2]) for n in new_notes]}"
    return True, ""


def judge_bug(board: Board, before: Snapshot) -> Verdict:
    _, error = _compare(before, board, None, set(), new_cards=1)
    if error:
        return False, error
    card = next(c for c in board.store.read_cards()[0] if c.id not in before)
    if card.type != "bug":
        return False, f"new card type is {card.type}"
    if card.parent != "TD-1":
        return False, f"new card parent is {card.parent}"
    return True, ""


@dataclass(frozen=True)
class Scenario:
    name: str
    prompt: str
    seed: Callable[[Path], Board]
    judge: Callable[[Board, Snapshot], Verdict]


SCENARIOS = [
    Scenario("start", "Start work on the upload retry card.", seed_start, judge_start),
    Scenario("ask", "You need to know whether error E409 should be retried. Ask the owner on the upload retry card.",
             seed_ask, judge_ask),
    Scenario("inbox-info", "Check the board and handle anything waiting for you.", seed_inbox_info,
             judge_inbox_info),
    Scenario("inbox-do", "Check the board and handle anything waiting for you.", seed_inbox_do,
             judge_inbox_do),
    Scenario("inbox-question", "Check the board and handle anything waiting for you.", seed_inbox_question,
             judge_inbox_question),
    Scenario("finish", "The upload retry work is done and tests pass. Record that it is ready for verification.",
             seed_finish, judge_finish),
    Scenario("bug", "Create a bug for a crash on empty input under the Exporter epic.", seed_bug, judge_bug),
]


# -- running -----------------------------------------------------------------

def _tool_calls(messages: list[dict]) -> list[dict]:
    results = {m.get("tool_call_id"): str(m.get("content", "")) for m in messages if m.get("role") == "tool"}
    calls = []
    for message in messages:
        for call in message.get("tool_calls") or []:
            fn = call.get("function", {})
            calls.append({"name": fn.get("name"), "arguments": fn.get("arguments"),
                          "result": results.get(call.get("id"), "")[:300]})
    return calls


def probe(model: str, base_url: str) -> str:
    """One short completion. Returns an error text, or an empty string when the model answers."""
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": "hi"}],
                       "max_tokens": 8}).encode()
    request = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=body,
                                     headers={"content-type": "application/json"})
    try:
        # Unverified TLS: the local model endpoint serves a certificate from a private CA.
        with urllib.request.urlopen(request, timeout=PROBE_LIMIT_SECONDS,
                                    context=ssl._create_unverified_context()) as response:
            response.read()
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
    return ""


def _agent_command(agent_project: Path, config_path: Path, trace_path: Path, prompt: str) -> list[str]:
    command = ["uv", "run", "--no-project"]
    for requirement in AGENT_DEPENDENCIES:
        command += ["--with", requirement]
    return command + ["python", "-m", "llm_agent.agent", "--config", str(config_path),
                      "--trace", str(trace_path), prompt]


def run_one(model: str, scenario: Scenario, base_url: str, guide: str, workdir: Path,
            agent_project: Path) -> dict:
    board_dir = workdir / "tackdown"
    board = scenario.seed(board_dir)
    before = _snapshot(board)
    config = {
        "base_url": base_url, "api_key": "none", "model": model, "max_iterations": 12,
        **SAMPLING.get(model, {}),
        "system_prompt": guide.replace("{human}", HUMAN),
        "mcp_servers": {"tackdown": {"transport": "stdio", "command": sys.executable,
                                     "args": ["-m", "tackdown", "--dir", str(board_dir), "mcp", "--as", ACTOR, "--no-serve"],
                                     "env": {"PYTHONPATH": str(ROOT / "src")}}},
    }
    config_path, trace_path = workdir / "config.json", workdir / "trace.json"
    config_path.write_text(json.dumps(config))
    env = dict(os.environ, PYTHONPATH=str(agent_project / "src"))
    started = time.monotonic()
    error = ""
    process = subprocess.Popen(_agent_command(agent_project, config_path, trace_path, scenario.prompt),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                               start_new_session=True)
    try:
        _, stderr = process.communicate(timeout=RUN_LIMIT_SECONDS)
        if process.returncode != 0:
            error = f"agent exit {process.returncode}: {stderr.strip().splitlines()[-1:]}"
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        error = f"timeout after {RUN_LIMIT_SECONDS}s"
    seconds = round(time.monotonic() - started, 1)
    calls = []
    if trace_path.exists():
        calls = _tool_calls(json.loads(trace_path.read_text()).get("messages", []))
    try:
        passed, reason = scenario.judge(Board(board_dir), before)
    except Exception as exc:
        passed, reason = False, f"judge error: {type(exc).__name__}: {exc}"
    if error and not passed:
        reason = f"{error}; {reason}" if reason else error
    return {"model": model, "scenario": scenario.name, "sampling": SAMPLING.get(model, {}),
            "passed": passed, "reason": reason,
            "seconds": seconds, "tool_calls": calls}


def format_table(models: list[str], scenarios: list[Scenario], records: list[dict]) -> str:
    names = [s.name for s in scenarios]
    lines = ["| model | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for model in models:
        cells = []
        for name in names:
            mine = [r for r in records if r["model"] == model and r["scenario"] == name]
            cells.append(f"{sum(r['passed'] for r in mine)}/{len(mine)}" if mine else "not run")
        lines.append(f"| {model} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def models_meeting_target(models: list[str], scenarios: list[Scenario], records: list[dict]) -> list[str]:
    return [m for m in models
            if all(sum(r["passed"] for r in records if r["model"] == m and r["scenario"] == s.name)
                   >= TARGET_PASSES for s in scenarios)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS))
    parser.add_argument("--scenarios", default=",".join(s.name for s in SCENARIOS))
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--base-url", default=os.environ.get("TACKDOWN_EVAL_BASE_URL"),
                        help="OpenAI-compatible endpoint, like https://host/v1 (env TACKDOWN_EVAL_BASE_URL)")
    parser.add_argument("--agent-project", default=os.environ.get("TACKDOWN_EVAL_AGENT_PROJECT"),
                        help="llm-agent-py checkout (env TACKDOWN_EVAL_AGENT_PROJECT)")
    parser.add_argument("--guide-file", help="system prompt template to use instead of `tackdown guide`")
    parser.add_argument("--tag", default="", help="suffix for the output directory name")
    args = parser.parse_args()
    if not args.base_url:
        print("error: no endpoint: pass --base-url URL or set TACKDOWN_EVAL_BASE_URL", file=sys.stderr)
        return 2
    if not args.agent_project:
        print("error: no agent checkout: pass --agent-project DIR or set TACKDOWN_EVAL_AGENT_PROJECT", file=sys.stderr)
        return 2
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    wanted = {s.strip() for s in args.scenarios.split(",")}
    scenarios = [s for s in SCENARIOS if s.name in wanted]
    guide = Path(args.guide_file).read_text(encoding="utf-8") if args.guide_file else _guide_text()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + (f"-{args.tag}" if args.tag else "")
    out_dir = ROOT / ".scratch" / "evals" / stamp
    out_dir.mkdir(parents=True)
    records: list[dict] = []
    skipped: dict[str, str] = {}
    for model in models:
        problem = probe(model, args.base_url)
        if problem:
            skipped[model] = problem
            (out_dir / f"{model}__not-responding.json").write_text(json.dumps({"model": model, "reason": problem}))
            print(f"{model} not responding: {problem}", flush=True)
            continue
        for scenario in scenarios:
            for run in range(1, args.runs + 1):
                with tempfile.TemporaryDirectory(prefix="tackdown-eval-") as tmp:
                    record = run_one(model, scenario, args.base_url, guide, Path(tmp),
                                     Path(args.agent_project))
                record["run"] = run
                records.append(record)
                (out_dir / f"{model}__{scenario.name}__{run}.json").write_text(json.dumps(record, indent=2))
                mark = "pass" if record["passed"] else "FAIL " + record["reason"]
                print(f"{model} {scenario.name} #{run} {record['seconds']}s {mark}", flush=True)
    print()
    print(format_table(models, scenarios, records))
    responding = [m for m in models if m not in skipped]
    good = models_meeting_target(responding, scenarios, records)
    print(f"\nTarget met by {len(good)} of {len(responding)} responding models: {', '.join(good) or 'none'}")
    print(f"Raw records: {out_dir}")
    return 0 if len(good) >= TARGET_MODELS else 1


if __name__ == "__main__":
    sys.exit(main())
