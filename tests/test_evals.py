"""The eval seeds and judges, checked without a model: a correct run passes, a wrong one fails."""

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "evals" / "run_evals.py"
_SPEC = importlib.util.spec_from_file_location("run_evals", _PATH)
evals = importlib.util.module_from_spec(_SPEC)
sys.modules.setdefault("run_evals", evals)
_SPEC.loader.exec_module(evals)

ACTOR = evals.ACTOR


def _seeded(tmp_path, name):
    scenario = next(s for s in evals.SCENARIOS if s.name == name)
    board = scenario.seed(tmp_path / "tackdown")
    return scenario, board, evals._snapshot(board)


def test_inbox_scenarios_replace_the_single_inbox_scenario():
    names = [s.name for s in evals.SCENARIOS]
    assert "inbox" not in names and {"inbox-info", "inbox-do"} <= set(names)


@pytest.mark.parametrize("name", ["inbox-info", "inbox-do"])
def test_inbox_seed_reaches_the_model_without_a_mention_or_question(tmp_path, name):
    _, board, _ = _seeded(tmp_path, name)
    items = board.store.read_inbox(ACTOR)
    assert items and all(i.card == "TD-3" for i in items)
    card = board.show("TD-3")
    assert card.state == "active" and card.assignee == ACTOR
    assert all(n.kind in ("note", "change") and f"@{ACTOR}" not in n.text for n in card.notes)


def test_inbox_info_passes_on_ack_only(tmp_path):
    scenario, board, before = _seeded(tmp_path, "inbox-info")
    assert scenario.judge(board, before)[0] is False
    board.ack("all", actor=ACTOR)
    assert scenario.judge(board, before) == (True, "")


@pytest.mark.parametrize("act", [
    lambda b: b.note("TD-3", "Noted.", actor=ACTOR),
    lambda b: b.edit("TD-3", priority="urgent", actor=ACTOR),
    lambda b: b.edit("TD-3", state="verify", actor=ACTOR),
    lambda b: b.edit("TD-4", state="active", actor=ACTOR),
])
def test_inbox_info_fails_on_any_other_change(tmp_path, act):
    scenario, board, before = _seeded(tmp_path, "inbox-info")
    act(board)
    board.ack("all", actor=ACTOR)
    assert scenario.judge(board, before)[0] is False


def test_inbox_do_passes_on_exactly_the_requested_change(tmp_path):
    scenario, board, before = _seeded(tmp_path, "inbox-do")
    board.edit("TD-3", labels=["finance"], note="Added the label.", actor=ACTOR)
    assert scenario.judge(board, before)[0] is False
    board.ack("all", actor=ACTOR)
    assert scenario.judge(board, before) == (True, "")


@pytest.mark.parametrize("act", [
    lambda b: None,
    lambda b: b.edit("TD-3", labels=["finance", "report"], actor=ACTOR),
    lambda b: b.edit("TD-3", labels=["finance"], state="verify", actor=ACTOR),
    lambda b: (b.edit("TD-3", labels=["finance"], actor=ACTOR), b.note("TD-4", "x", actor=ACTOR)),
    lambda b: (b.edit("TD-3", labels=["finance"], actor=ACTOR),
               b.note("TD-3", "Which label?", kind="question", actor=ACTOR)),
])
def test_inbox_do_fails_on_a_missing_or_extra_change(tmp_path, act):
    scenario, board, before = _seeded(tmp_path, "inbox-do")
    act(board)
    board.ack("all", actor=ACTOR)
    assert scenario.judge(board, before)[0] is False


def test_inbox_question_seed_is_a_question_mentioning_the_model(tmp_path):
    _, board, _ = _seeded(tmp_path, "inbox-question")
    items = board.store.read_inbox(ACTOR)
    assert [(i.card, i.sender, i.summary.split(":")[0]) for i in items] == \
        [("TD-3", evals.HUMAN, "change"), ("TD-3", evals.HUMAN, "question")]
    question = board.show("TD-3").notes[-1]
    assert question.kind == "question" and f"@{ACTOR}" in question.text and question.id == items[1].note


def test_inbox_question_passes_on_answer_and_ack(tmp_path):
    scenario, board, before = _seeded(tmp_path, "inbox-question")
    question = board.show("TD-3").notes[-1].id
    board.note("TD-3", "Yes, keep it for existing files.", kind="answer", to=question, actor=ACTOR)
    assert scenario.judge(board, before)[0] is False
    board.ack("all", actor=ACTOR)
    assert scenario.judge(board, before) == (True, "")


@pytest.mark.parametrize("act", [
    lambda b, q: None,
    lambda b, q: b.note("TD-3", "Yes.", actor=ACTOR),
    lambda b, q: (b.note("TD-3", "Yes.", kind="answer", to=q, actor=ACTOR),
                  b.edit("TD-3", state="active", actor=ACTOR)),
    lambda b, q: (b.note("TD-3", "Yes.", kind="answer", to=q, actor=ACTOR),
                  b.note("TD-4", "x", actor=ACTOR)),
])
def test_inbox_question_fails_without_an_answer_or_with_other_changes(tmp_path, act):
    scenario, board, before = _seeded(tmp_path, "inbox-question")
    act(board, board.show("TD-3").notes[-1].id)
    board.ack("all", actor=ACTOR)
    assert scenario.judge(board, before)[0] is False


@pytest.mark.parametrize("name", ["inbox-info", "inbox-do", "inbox-question"])
def test_inbox_judges_fail_when_the_inbox_is_not_acknowledged(tmp_path, name):
    scenario, board, before = _seeded(tmp_path, name)
    card = board.show("TD-3")
    if name == "inbox-do":
        board.edit("TD-3", labels=["finance"], actor=ACTOR)
    if name == "inbox-question":
        board.note("TD-3", "Yes.", kind="answer", to=card.notes[-1].id, actor=ACTOR)
    passed, reason = scenario.judge(board, before)
    assert passed is False and "inbox items left" in reason


def test_start_and_finish_pass_when_done_through_the_board_with_no_change_note(tmp_path):
    scenario, board, before = _seeded(tmp_path, "start")
    card = board.edit("TD-2", state="active", actor=ACTOR).card
    assert card.notes == [] and scenario.judge(board, before) == (True, "")
    scenario, board, before = _seeded(tmp_path / "finish", "finish")
    card = board.edit("TD-2", state="verify", note="Done, tests pass.", actor=ACTOR).card
    added = card.notes[len(before["TD-2"][1]):]
    assert [n.kind for n in added] == ["note"] and scenario.judge(board, before) == (True, "")
    scenario, board, before = _seeded(tmp_path / "do", "inbox-do")
    board.edit("TD-3", labels=["finance"], actor=ACTOR)
    board.ack("all", actor=ACTOR)
    assert board.show("TD-3").notes[len(before["TD-3"][1]):] == [] and scenario.judge(board, before)[0]
