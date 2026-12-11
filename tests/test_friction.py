"""Lower setup friction (design section 20): optional init keys, self-registration, routing, MCP identity."""

import json

import pytest

from tackdown import files
from tackdown.cli import main
from tackdown.errors import BadRequest
from tackdown.store import Store, derive_prefix, init_board

# -- 20.1 init without arguments ------------------------------------------------------------


@pytest.mark.parametrize("name, prefix", [
    ("my-project", "MP"), ("tackdown", "TA"), ("table formatter v2", "TFV"), ("2048", "TD"),
    ("a", "TD"), ("", "TD"), ("one two three four five", "OTTF"), ("x_1", "X1"), ("v2 thing", "VT"),
    ("2nd project", "TD"), ("Über", "TD"), ("Øre Sund", "TD"),
])
def test_prefix_is_derived_from_the_name(name, prefix):
    assert derive_prefix(name) == prefix


def test_init_without_arguments(tmp_path):
    project = tmp_path / "my-project"
    store = init_board(project / "tackdown")
    config = store.read_config()
    assert (config.name, config.prefix, config.human, config.agents, config.default_owner) == (
        "my-project", "MP", "user", [], None)
    text = (project / "tackdown" / "board.md").read_text()
    assert "default_owner" not in text and "agents: []" in text
    assert config.default_agent is None


def test_init_default_owner_must_be_an_agent(tmp_path):
    with pytest.raises(BadRequest, match="default_owner"):
        init_board(tmp_path / "a" / "tackdown", default_owner="claude")
    with pytest.raises(BadRequest, match="default_owner"):
        init_board(tmp_path / "b" / "tackdown", agents=["codex"], default_owner="claude")


def test_default_agent_is_default_owner_else_the_first_agent(tmp_path):
    first = init_board(tmp_path / "a" / "tackdown", agents=["codex", "claude"]).read_config()
    assert first.default_owner is None and first.default_agent == "codex"
    chosen = init_board(tmp_path / "b" / "tackdown", agents=["codex", "claude"],
                        default_owner="claude").read_config()
    assert chosen.default_agent == "claude"


def test_board_with_both_keys_is_written_back_unchanged(tmp_path):
    root = tmp_path / "tackdown"
    init_board(root, name="Demo", prefix="DM", agents=["claude", "alpha"], default_owner="claude")
    before = (root / "board.md").read_bytes()
    assert b"default_owner: claude" in before
    store = Store(root)
    store.write_config(store.read_config())
    assert (root / "board.md").read_bytes() == before


def test_board_without_the_optional_keys_parses_and_round_trips():
    text = '---\nname: "Demo"\nprefix: DM\nhuman: user\nagents: []\ncommit: off\n---\n'
    config = files.parse_board(text, "board.md")
    assert config.agents == [] and config.default_owner is None
    assert files.emit_board(config) == text
    no_agents_key = files.parse_board('---\nname: "Demo"\nprefix: DM\nhuman: user\n---\n', "board.md")
    assert no_agents_key.agents == []


def test_check_accepts_a_board_without_agents_or_default_owner(tmp_path):
    from tackdown.board import Board

    assert Board(init_board(tmp_path / "p" / "tackdown").root).check() == []


def test_cli_init_without_arguments(tmp_path, capsys, monkeypatch):
    project = tmp_path / "table formatter v2"
    project.mkdir()
    monkeypatch.chdir(project)
    assert main(["init"]) == 0
    out = capsys.readouterr().out
    assert 'Next: tackdown --as NAME add "First task"' in out
    config = Store(project / "tackdown").read_config()
    assert (config.name, config.prefix, config.agents, config.default_owner) == (
        "table formatter v2", "TFV", [], None)


def test_cli_init_names_the_default_agent_when_agents_are_given(tmp_path, capsys):
    d = str(tmp_path / "tackdown")
    assert main(["init", "--dir", d, "--agents", "codex,claude", "--json"]) == 0
    assert "path" in json.loads(capsys.readouterr().out)
    assert main(["init", "--dir", str(tmp_path / "b" / "tackdown"), "--agents", "codex,claude"]) == 0
    assert 'Next: tackdown --as codex add "First task"' in capsys.readouterr().out
