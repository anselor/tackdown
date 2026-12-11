"""The card field `owner` is renamed `assignee` (design section 21)."""

import json
import re
from pathlib import Path

import pytest

from tackdown import views
from tackdown.board import Board
from tackdown.cli import main
from tackdown.mcp_server import tool_schemas
from tackdown.ops import OPS, run_op
from tackdown.store import Store, init_board

HTML = (Path(__file__).parent.parent / "src" / "tackdown" / "web" / "index.html").read_text()
GUIDE = (Path(__file__).parent.parent / "src" / "tackdown" / "guide.md").read_text()
SKILL = (Path(__file__).parent.parent / "skills" / "tackdown" / "SKILL.md").read_text()

OLD_CARD = """---
id: TD-1
title: Old card
type: task
state: active
priority: normal
owner: alpha
created: 2026-12-01T10:00:00Z
updated: 2026-12-01T10:00:00Z
---

## Notes

### n1 2026-12-01T10:00:00Z user change
owner none -> alpha
"""


@pytest.fixture
def root(tmp_path):
    return init_board(tmp_path / "proj" / "tackdown", prefix="TD", agents=["alpha", "beta"]).root


def _card_file(root, name="TD-1"):
    return (root / "cards" / f"{name}.md")


# -- rule 1: card files ------------------------------------------------------------------------------

def test_old_owner_key_is_read_as_assignee_and_rewritten(root):
    _card_file(root).write_text(OLD_CARD)
    board = Board(root)
    assert board.show("TD-1").assignee == "alpha"
    assert board.check() == [] or all("owner" not in p.message for p in board.check())
    board.edit("TD-1", priority="high", actor="beta")
    text = _card_file(root).read_text()
    assert "assignee: alpha\n" in text and not re.search(r"^owner:", text, re.M)
    assert "owner none -> alpha" in text                         # old notes stay as written


def test_both_keys_assignee_wins_and_check_warns(root):
    _card_file(root).write_text(OLD_CARD.replace("owner: alpha\n", "owner: alpha\nassignee: beta\n"))
    board = Board(root)
    assert board.show("TD-1").assignee == "beta"
    found = [(p.level, p.path, p.message) for p in board.check() if "owner" in p.message]
    assert found == [("warning", "cards/TD-1.md", "both assignee and owner are set: assignee is used, "
                                                   "owner is dropped on the next write")]
    board.edit("TD-1", priority="high", actor="beta")
    assert not re.search(r"^owner:", _card_file(root).read_text(), re.M)


def test_new_cards_are_written_with_assignee(root):
    Board(root).add("x", assignee="alpha", actor="user")
    text = _card_file(root).read_text()
    assert "assignee: alpha\n" in text and "owner" not in text


# -- rule 2: board.md --------------------------------------------------------------------------------

def _board_md(root):
    return root / "board.md"


def test_default_owner_is_read_as_default_agent_and_rewritten(root):
    path = _board_md(root)
    path.write_text(path.read_text().replace("agents:", "default_owner: beta\nagents:"))
    store = Store(root)
    config = store.read_config()
    assert config.default_agent == "beta" and config.effective_default_agent == "beta"
    assert all("default" not in p.message for p in Board(root).check())
    store.write_config(config)
    text = path.read_text()
    assert "default_agent: beta\n" in text and "default_owner" not in text


def test_both_default_keys_default_agent_wins_and_check_warns(root):
    path = _board_md(root)
    path.write_text(path.read_text().replace("agents:", "default_owner: alpha\ndefault_agent: beta\nagents:"))
    assert Store(root).read_config().default_agent == "beta"
    found = [(p.level, p.path, p.message) for p in Board(root).check() if "default_owner" in p.message]
    assert found == [("warning", "board.md", "both default_agent and default_owner are set: default_agent is "
                                             "used, default_owner is dropped on the next write")]


def test_init_writes_default_agent(tmp_path, capsys):
    d = str(tmp_path / "tackdown")
    assert main(["init", "--dir", d, "--agents", "alpha,beta", "--default-agent", "beta"]) == 0
    assert "default_agent: beta\n" in (tmp_path / "tackdown" / "board.md").read_text()


# -- rule 3: operations ------------------------------------------------------------------------------

def test_python_api_uses_assignee(root):
    board = Board(root)
    card = board.add("x", assignee="alpha", actor="user").card
    assert card.assignee == "alpha"
    assert [c.id for c in board.list(assignee="alpha").cards] == [card.id]
    assert board.edit(card.id, assignee="none", actor="user").card.assignee is None
    with pytest.raises(TypeError):
        board.add("y", owner="alpha", actor="user")
    with pytest.warns(DeprecationWarning):
        assert card.owner == "alpha"


def test_mcp_tools_expose_assignee_only():
    for schema in tool_schemas():
        props = schema["inputSchema"]["properties"]
        assert "owner" not in props
        if schema["name"] in ("tackdown_list", "tackdown_add", "tackdown_edit"):
            assert "assignee" in props


def test_param_descriptions():
    by = {op.name: {p.name: p.help for p in op.params} for op in OPS}
    assert by["add"]["assignee"] == by["list"]["assignee"] == "Agent or person the card is assigned to."
    assert by["edit"]["assignee"] == "Agent or person to assign the card to, or none to clear."


def test_json_output_uses_assignee(root, capsys):
    d = str(root)
    assert main(["--dir", d, "--as", "alpha", "add", "x", "--assignee", "alpha", "--json"]) == 0
    card = json.loads(capsys.readouterr().out)["card"]
    assert card["assignee"] == "alpha" and "owner" not in card
    assert main(["--dir", d, "list", "--assignee", "alpha", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["cards"][0]["assignee"] == "alpha"


@pytest.mark.parametrize("command", [["list"], ["add", "y", "--as", "alpha"], ["edit", "TD-1", "--as", "alpha"]])
def test_cli_owner_is_a_hidden_alias(root, capsys, command):
    Board(root).add("x", actor="user")
    d = str(root)
    assert main(["--dir", d, *command, "--owner", "beta", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    cards = out["cards"] if "cards" in out else [out["card"]]
    assert all(c["assignee"] == "beta" for c in cards)
    try:
        main([command[0], "--help"])
    except SystemExit:
        pass
    help_text = capsys.readouterr().out
    assert "--assignee" in help_text and "--owner" not in help_text


def test_http_card_json_uses_assignee(root):
    from tackdown.server import _card_json                            # noqa: PLC0415

    card = Board(root).add("x", assignee="alpha", actor="user").card
    data = _card_json(card, False)
    assert data["assignee"] == "alpha" and "owner" not in data


# -- rule 4: text output -----------------------------------------------------------------------------

def test_rows_and_show_print_assignee(root):
    board = Board(root)
    card = board.add("x", assignee="alpha", actor="user").card
    _, text = run_op(board, "list", {}, None)
    assert "assignee=alpha" in text and "owner" not in text
    plain = board.add("y", actor="user").card
    _, text = run_op(board, "show", {"id": plain.id}, None)
    assert "assignee=none" in text.splitlines()[1]


def test_edit_result_line_when_active_assigns_you(root):
    board = Board(root)
    card = board.add("x", actor="user").card
    _, text = run_op(board, "edit", {"id": card.id, "state": "active"}, "alpha")
    assert text.splitlines()[1] == f"{card.id} is now assigned to you (alpha)."


def test_change_note_and_errors_say_assignee(root):
    board = Board(root)
    card = board.add("x", assignee="alpha", actor="user").card
    board.edit(card.id, assignee="beta", actor="user")
    assert board.show(card.id).notes[-1].text == "assignee alpha -> beta"
    with pytest.raises(Exception, match="invalid assignee 'nobody'"):
        board.add("y", assignee="nobody", actor="user")
    with pytest.raises(Exception, match="mine and assignee conflict"):
        board.list(mine=True, assignee="beta", actor="alpha")


def test_old_change_notes_still_display(root):
    _card_file(root).write_text(OLD_CARD)
    _, text = run_op(Board(root), "show", {"id": "TD-1"}, None)
    assert "owner none -> alpha" in text


# -- rule 5: views and the page ----------------------------------------------------------------------

def test_views_owner_key_is_read_as_assignee_and_written_back(root):
    board = Board(root)
    (root / "views.json").write_text(json.dumps([{"name": "Mine", "filters": {"owner": "alpha"}}]))
    assert views.read_views(board) == [{"name": "Mine", "filters": {"assignee": "alpha"}}]
    assert views.problems(board) == []
    views.save_views(board, views.read_views(board))
    assert json.loads((root / "views.json").read_text())[0]["filters"] == {"assignee": "alpha"}


def test_views_both_keys_assignee_wins():
    assert views.validate([{"name": "v", "filters": {"owner": "a", "assignee": "b"}}])[0]["filters"] == \
        {"assignee": "b"}


def test_page_labels_and_old_state():
    assert ">Assignee <select" in HTML and '"Unassigned"' in HTML and 'fact("Assignee"' in HTML
    assert "Owner" not in HTML and "Unowned" not in HTML and "unowned" not in HTML
    assert 'get("assignee") || get("owner")' in HTML
    assert "c.owner" not in HTML


# -- rule 7: guide -----------------------------------------------------------------------------------

def test_guide_lines():
    line = ("If the card has no assignee, state=active assigns it to you. Set assignee only to take a card "
            "assigned to someone else, and only if asked.")
    for text in (GUIDE, SKILL):
        assert line in text
        assert "Filter with state, type, assignee, milestone" in text
        assert "priority, assignee as needed" in text
        assert 'Words like "the owner" or "the person" mean' in text


# -- review 3 ----------------------------------------------------------------------------------------

def test_init_default_owner_is_a_hidden_alias(tmp_path, capsys):
    d = str(tmp_path / "tackdown")
    assert main(["init", "--dir", d, "--agents", "alpha,beta", "--default-owner", "beta"]) == 0
    assert "default_agent: beta\n" in (tmp_path / "tackdown" / "board.md").read_text()
    capsys.readouterr()
    try:
        main(["init", "--help"])
    except SystemExit:
        pass
    help_text = capsys.readouterr().out
    assert "--default-agent" in help_text and "--default-owner" not in help_text
    assert "Default: the first agent" not in help_text


def test_person_note_on_a_legacy_owner_card_reaches_that_agent(root):
    _card_file(root).write_text(OLD_CARD.replace("state: active", "state: todo").replace("owner: alpha", "owner: beta"))
    board = Board(root)
    board.note("TD-1", "Please look at the logs.", actor="user")
    assert [i.id for i in board.store.read_inbox("beta")] == ["TD-1#n2"]
    assert board.store.read_inbox("alpha") == []


@pytest.mark.parametrize("value", ["", "none", "None"])
def test_legacy_card_with_empty_or_none_owner_has_no_assignee(root, value):
    _card_file(root).write_text(OLD_CARD.replace("state: active", "state: todo")
                                .replace("owner: alpha", f"owner: {value}".rstrip()))
    board = Board(root)
    assert board.show("TD-1").assignee is None
    assert [p for p in board.check() if "TD-1" in p.path] == []
    board.note("TD-1", "Please look.", actor="user")
    assert [i.id for i in board.store.read_inbox("alpha")] == ["TD-1#n2"]     # the default agent


def test_version_is_0_2_0_and_changelog_states_compatibility():
    import tackdown

    assert tackdown.__version__ == "0.2.0"
    changelog = (Path(__file__).parent.parent / "CHANGELOG.md").read_text()
    assert changelog.splitlines()[2].startswith("## 0.2.0")
    assert "cannot be read by 0.1.0" in changelog


# -- mcp notes a page server of another version -------------------------------------------------------

def test_mcp_notes_a_running_server_of_another_version_once(tmp_path, capsys, monkeypatch):
    from tackdown import cli
    from tackdown import registry as registries

    monkeypatch.setattr(cli, "_version_noted", False)
    monkeypatch.setattr(registries, "ensure_server", lambda *a, **k: (None, {"port": 1}, False))
    monkeypatch.setattr(registries, "server_info", lambda entry: {"tackdown": "0.1.0"})
    cli._start_page_server(tmp_path)
    cli._start_page_server(tmp_path)
    out, err = capsys.readouterr()
    import tackdown
    assert out == ""
    assert err == (f"Note: the running server is tackdown 0.1.0 and this is {tackdown.__version__}; "
                   "run tackdown serve --stop, then serve again, to use this version.\n")


@pytest.mark.parametrize("started, running", [(False, None), (True, "0.1.0")])
def test_mcp_no_version_note_for_the_same_version_or_a_new_server(tmp_path, capsys, monkeypatch, started, running):
    import tackdown
    from tackdown import cli
    from tackdown import registry as registries

    monkeypatch.setattr(cli, "_version_noted", False)
    monkeypatch.setattr(registries, "ensure_server", lambda *a, **k: (None, {"port": 1}, started))
    monkeypatch.setattr(registries, "server_info", lambda entry: {"tackdown": running or tackdown.__version__})
    cli._start_page_server(tmp_path)
    assert capsys.readouterr() == ("", "")
