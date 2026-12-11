"""Saved views: views.json in the board directory (design section 15.4)."""

import json
import shutil
import subprocess

import pytest

from conftest import board_problems
from tackdown import views
from tackdown.errors import BadRequest, BoardError


def _view(name="Bugs", **filters):
    return {"name": name, "filters": filters or {"type": "bug"}}


def test_no_file_means_no_views(board):
    assert views.read_views(board) == []


def test_save_and_read_back(board):
    saved = views.save_views(board, [
        _view("Release 5 bugs", milestone="M5", type="bug", group="epic"),
        _view("Mine", assignee="alpha", label="ui", text="export", epic="TD-1", group="none"),
        _view("Empty filters", **{}),
    ])
    assert saved.views == views.read_views(board)
    assert [v["name"] for v in saved.views] == ["Release 5 bugs", "Mine", "Empty filters"]
    raw = json.loads((board.store.root / "views.json").read_text())
    assert raw == saved.views and saved.warnings == []
    assert not list(board.store.root.glob("views.json.tmp-*"))


def test_names_have_spaces_collapsed(board):
    saved = views.save_views(board, [{"name": "  Release   5  ", "filters": {"text": " two  words "}}])
    assert saved.views == [{"name": "Release 5", "filters": {"text": " two  words "}}]


@pytest.mark.parametrize("bad", ["\n", "\r\n", "\r", "\t", "\x00", "\x1b", "\x7f", "\x85", "\u2028", "\u2029"])
def test_control_characters_and_line_separators_are_refused(board, bad):
    with pytest.raises(BadRequest, match="view 1: name must be one line without control characters"):
        views.save_views(board, [{"name": f"a{bad}b", "filters": {}}])
    for key in ("text", "assignee", "milestone"):
        with pytest.raises(BadRequest, match=f"view 1: filter {key} must be one line without control characters"):
            views.save_views(board, [{"name": "x", "filters": {key: f"a{bad}b"}}])
    assert views.read_views(board) == []


def test_empty_list_clears(board):
    views.save_views(board, [_view()])
    assert views.save_views(board, []).views == [] and views.read_views(board) == []


@pytest.mark.parametrize("data, needle", [
    ({"name": "x"}, "JSON list"),
    ("x", "JSON list"),
    ([_view(f"v{i}") for i in range(51)], "at most 50"),
    (["x"], "view 1: must be an object"),
    ([{"filters": {}}], "view 1: missing key 'name'"),
    ([{"name": "x"}], "view 1: missing key 'filters'"),
    ([{"name": "x", "filters": {}, "color": "red"}], "unknown key 'color': use name, filters"),
    ([{"name": 3, "filters": {}}], "name must be a string"),
    ([{"name": "   ", "filters": {}}], "1 to 40 characters"),
    ([{"name": "x" * 41, "filters": {}}], "1 to 40 characters"),
    ([_view("Same"), _view("Same")], "view 2: name 'Same' is used by view 1"),
    ([{"name": "x", "filters": []}], "filters must be an object"),
    ([{"name": "x", "filters": {"state": "todo"}}],
     "unknown filter 'state': use milestone, type, assignee, label, text, epic, group"),
    ([{"name": "x", "filters": {"assignee": 3}}], "filter assignee must be a string"),
    ([{"name": "x", "filters": {"assignee": None}}], "filter assignee must be a string"),
    ([{"name": "x", "filters": {"type": "story"}}], "use epic, feature, bug, task or an empty string"),
    ([{"name": "x", "filters": {"group": "assignee"}}], "use none, epic, milestone or an empty string"),
    ([{"name": "x", "filters": {"text": "a\nb"}}], "filter text must be one line without control characters"),
    ([{"name": "x", "filters": {"text": "a" * 201}}], "at most 200 characters"),
])
def test_invalid_views_are_refused_with_one_line_and_nothing_is_written(board, data, needle):
    views.save_views(board, [_view("Kept")])
    with pytest.raises(BadRequest) as error:
        views.save_views(board, data)
    assert needle in str(error.value) and "\n" not in str(error.value)
    assert views.read_views(board) == [_view("Kept")]


def test_fifty_views_and_forty_character_names_are_accepted(board):
    data = [_view(f"{i:02d}" + "x" * 38) for i in range(50)]
    assert len(views.save_views(board, data).views) == 50


def test_save_waits_for_the_board_lock(board):
    with board.store.lock():
        with pytest.raises(BoardError, match="locked"):
            views.save_views(board, [_view()], timeout=0.2)
    assert views.read_views(board) == []


def test_damaged_file_is_a_board_error_and_a_check_error(board):
    path = board.store.root / "views.json"
    path.write_text("[{]")
    with pytest.raises(BoardError, match="views.json"):
        views.read_views(board)
    assert [(p.level, p.path) for p in board_problems(board)] == [("error", "views.json")]
    path.write_text(json.dumps([{"name": "x", "filters": {"colour": "red"}}]))
    found = [(p.level, p.path, p.message) for p in board_problems(board)]
    assert found == [("error", "views.json", "view 1: unknown filter 'colour': use milestone, type, assignee, "
                                             "label, text, epic, group")]
    path.write_text(json.dumps([_view()]))
    assert board_problems(board) == []


def test_save_collects_the_commit_warning(board):
    board._after_write = lambda message: f"warned: {message}"
    assert views.save_views(board, [_view(), _view("Two")]).warnings == ["warned: tackdown: views (2 saved)"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_auto_commit_includes_views_json(tmp_path):
    from test_gitcommit import _make, run
    board = _make(tmp_path, "auto")
    repo = board.store.root.parent
    views.save_views(board, [_view()])
    assert run(repo, "git", "log", "-1", "--format=%s").strip() == "tackdown: views (1 saved)"
    assert run(repo, "git", "show", "--name-only", "--format=", "HEAD").split() == ["tackdown/views.json"]
    assert subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True,
                          text=True).stdout == ""
