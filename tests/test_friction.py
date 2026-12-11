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
    assert (config.name, config.prefix, config.human, config.agents, config.default_agent) == (
        "my-project", "MP", "user", [], None)
    text = (project / "tackdown" / "board.md").read_text()
    assert "default_agent" not in text and "agents: []" in text
    assert config.effective_default_agent is None


def test_init_default_agent_must_be_an_agent(tmp_path):
    with pytest.raises(BadRequest, match="default_agent"):
        init_board(tmp_path / "a" / "tackdown", default_agent="claude")
    with pytest.raises(BadRequest, match="default_agent"):
        init_board(tmp_path / "b" / "tackdown", agents=["codex"], default_agent="claude")


def test_default_agent_is_default_agent_else_the_first_agent(tmp_path):
    first = init_board(tmp_path / "a" / "tackdown", agents=["codex", "claude"]).read_config()
    assert first.default_agent is None and first.effective_default_agent == "codex"
    chosen = init_board(tmp_path / "b" / "tackdown", agents=["codex", "claude"],
                        default_agent="claude").read_config()
    assert chosen.effective_default_agent == "claude"


def test_board_with_both_keys_is_written_back_unchanged(tmp_path):
    root = tmp_path / "tackdown"
    init_board(root, name="Demo", prefix="DM", agents=["claude", "alpha"], default_agent="claude")
    before = (root / "board.md").read_bytes()
    assert b"default_agent: claude" in before
    store = Store(root)
    store.write_config(store.read_config())
    assert (root / "board.md").read_bytes() == before


def test_board_without_the_optional_keys_parses_and_round_trips():
    text = '---\nname: "Demo"\nprefix: DM\nhuman: user\nagents: []\ncommit: off\n---\n'
    config = files.parse_board(text, "board.md")
    assert config.agents == [] and config.default_agent is None
    assert files.emit_board(config) == text
    no_agents_key = files.parse_board('---\nname: "Demo"\nprefix: DM\nhuman: user\n---\n', "board.md")
    assert no_agents_key.agents == []


def test_check_accepts_a_board_without_agents_or_default_agent(tmp_path):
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
    assert (config.name, config.prefix, config.agents, config.default_agent) == (
        "table formatter v2", "TFV", [], None)


def test_cli_init_names_the_default_agent_when_agents_are_given(tmp_path, capsys):
    d = str(tmp_path / "tackdown")
    assert main(["init", "--dir", d, "--agents", "codex,claude", "--json"]) == 0
    assert "path" in json.loads(capsys.readouterr().out)
    assert main(["init", "--dir", str(tmp_path / "b" / "tackdown"), "--agents", "codex,claude"]) == 0
    assert 'Next: tackdown --as codex add "First task"' in capsys.readouterr().out


# -- 20.2 agents register themselves ------------------------------------------------------------

from tackdown.board import Board  # noqa: E402
from tackdown.store import NAME_RULE  # noqa: E402


@pytest.fixture
def empty_board(tmp_path):
    return Board(init_board(tmp_path / "proj" / "tackdown").root)


def agents(board):
    return board.store.read_config().agents


def test_acting_adds_the_agent_and_the_result_does_not_say_so(empty_board):
    result = empty_board.add("First", actor="codex")
    assert agents(empty_board) == ["codex"] and result.warnings == []
    assert empty_board.add("Second", actor="Claude").card.id == "PR-2"
    assert agents(empty_board) == ["codex", "claude"]
    assert empty_board.add("Third", actor="CODEX").card.id == "PR-3"
    assert agents(empty_board) == ["codex", "claude"]


@pytest.mark.parametrize("call", [
    lambda b, card: b.edit(card, priority="high", actor="newbie"),
    lambda b, card: b.note(card, "hello", actor="newbie"),
    lambda b, card: b.ack("all", actor="newbie"),
    lambda b, card: b.status(actor="newbie"),
    lambda b, card: b.list(mine=True, actor="newbie"),
    lambda b, card: b.wait_for_inbox("newbie", 0),
])
def test_every_operation_with_an_identity_registers(empty_board, call):
    card = empty_board.add("x", actor="codex").card.id
    call(empty_board, card)
    assert agents(empty_board) == ["codex", "newbie"]


def test_list_without_mine_and_show_do_not_register(empty_board):
    card = empty_board.add("x", actor="codex").card.id
    empty_board.list(actor="reader")
    empty_board.show(card)
    assert agents(empty_board) == ["codex"]


def test_the_person_is_never_added(empty_board):
    empty_board.add("x", actor="User")
    assert agents(empty_board) == []


@pytest.mark.parametrize("name", ["Bad Name", "none", "all", "NONE", "-x", "x" * 41, "a/b", ""])
def test_invalid_names_are_refused_with_one_line(empty_board, name):
    with pytest.raises(BadRequest) as info:
        empty_board.add("x", actor=name)
    assert "\n" not in str(info.value) and "invalid name" in str(info.value)
    assert agents(empty_board) == []


def test_the_refusal_names_the_rule(empty_board):
    with pytest.raises(BadRequest, match=NAME_RULE.replace(".", r"\.")):
        empty_board.status(actor="Bad Name")


def test_valid_names_include_digits_dots_and_forty_characters(empty_board):
    for name in ("2bot", "gpt-5.1", "a_b", "x" * 40):
        empty_board.status(actor=name)
    assert agents(empty_board) == ["2bot", "gpt-5.1", "a_b", "x" * 40]


def test_owner_filters_and_mentions_still_need_a_known_name(empty_board):
    card = empty_board.add("x", actor="codex").card.id
    with pytest.raises(BadRequest, match="use one of user, codex"):
        empty_board.edit(card, assignee="stranger", actor="codex")
    with pytest.raises(BadRequest, match="use one of user, codex"):
        empty_board.list(assignee="stranger")
    result = empty_board.note(card, "ask @claude about it", actor="codex")
    assert empty_board.store.read_inbox("codex") == [] and agents(empty_board) == ["codex"]
    assert not (empty_board.store.root / "inbox" / "claude.md").exists()
    assert result.warnings == []


def test_cli_as_a_new_name_works(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    d = str(tmp_path / "p" / "tackdown")
    assert main(["init", "--dir", d]) == 0
    capsys.readouterr()
    assert main(["--dir", d, "--as", "codex", "add", "From the CLI"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Created TD-1\n") and "codex" not in out
    assert Store(tmp_path / "p" / "tackdown").read_config().agents == ["codex"]
    monkeypatch.setenv("TACKDOWN_AGENT", "gemini")
    assert main(["--dir", d, "status"]) == 0
    assert Store(tmp_path / "p" / "tackdown").read_config().agents == ["codex", "gemini"]


def test_check_warns_about_an_agent_with_nothing(tmp_path):
    from tackdown.model import InboxItem

    board = Board(init_board(tmp_path / "p" / "tackdown", agents=["lead", "assignee", "writer", "held", "idle"],
                             default_agent="lead").root)
    board.add("owned", assignee="assignee", actor="user")
    card = board.add("noted", actor="user").card.id
    board.note(card, "hi", actor="writer")
    board.store.write_inbox("held", [InboxItem(f"{card}#n1", "2026-12-11T10:00:00Z", "writer", False, "s")])
    board.store.write_inbox("idle", [])
    found = [(p.level, p.path, p.message) for p in board.check()]
    assert found == [("warning", "board.md", "agent lead has no assigned card, has written no note and has no inbox items"),
                     ("warning", "board.md", "agent idle has no assigned card, has written no note and has no inbox items")]


@pytest.mark.skipif(__import__("shutil").which("git") is None, reason="git is not installed")
def test_auto_commit_records_the_join(tmp_path):
    import subprocess

    repo = tmp_path / "repo"
    store = init_board(repo / "tackdown")
    config = store.read_config()
    config.commit = "auto"
    store.write_config(config)

    def git(*args):
        return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    git("add", "-A")
    git("commit", "-q", "-m", "initial board")
    board = Board(store.root)
    board.status(actor="codex")
    board.add("x", actor="claude")
    log = git("log", "--format=%s").splitlines()
    assert log == ["tackdown: add RE-1 (claude)", "tackdown: agent claude joined",
                   "tackdown: agent codex joined", "initial board"]
    assert git("status", "--porcelain") == ""


# -- 20.5 what the person writes always reaches an agent -----------------------------------------

from conftest import make_card  # noqa: E402
from tackdown import draft  # noqa: E402


def inbox_ids(board, name):
    return [item.id for item in board.store.read_inbox(name)]


def routed_board(tmp_path, agents=("claude", "alpha", "beta"), default_agent=None):
    return Board(init_board(tmp_path / "r" / "tackdown", agents=list(agents), default_agent=default_agent).root)


@pytest.mark.parametrize("state", ["todo", "blocked", "verify", "done"])
def test_person_note_goes_to_the_owner_in_any_state(tmp_path, state):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", state=state, assignee="alpha")
    board.note("RE-1", "please look", actor="user")
    assert inbox_ids(board, "alpha") == ["RE-1#n1"]
    assert inbox_ids(board, "claude") == [] and inbox_ids(board, "user") == []


def test_person_note_on_an_unowned_card_goes_to_the_default_agent(tmp_path):
    first = routed_board(tmp_path / "a")
    make_card(first.store, "RE-1")
    first.note("RE-1", "please look", actor="user")
    assert inbox_ids(first, "claude") == ["RE-1#n1"]
    chosen = routed_board(tmp_path / "b", default_agent="beta")
    make_card(chosen.store, "RE-1")
    chosen.note("RE-1", "please look", actor="user")
    assert inbox_ids(chosen, "beta") == ["RE-1#n1"] and inbox_ids(chosen, "claude") == []


def test_person_note_with_no_agent_reaches_nobody(tmp_path):
    board = routed_board(tmp_path, agents=())
    make_card(board.store, "RE-1")
    board.note("RE-1", "anyone?", actor="user")
    assert list((board.store.root / "inbox").glob("*.md")) == []


def test_person_note_that_reaches_someone_is_not_also_sent_to_the_owner(tmp_path):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", assignee="alpha")
    board.note("RE-1", "@beta can you check", actor="user")
    assert inbox_ids(board, "beta") == ["RE-1#n1"] and inbox_ids(board, "alpha") == []


def test_the_author_never_receives(tmp_path):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", assignee="user")
    board.note("RE-1", "note to self @user", actor="user")
    assert inbox_ids(board, "user") == [] and inbox_ids(board, "claude") == ["RE-1#n1"]


def test_person_edit_note_and_change_notes_reach_the_owner(tmp_path):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", assignee="alpha")
    board.edit("RE-1", state="blocked", note="waiting on the vendor", actor="user")
    assert inbox_ids(board, "alpha") == ["RE-1#n1", "RE-1#n2"]


def test_submitted_batch_reaches_the_owner_or_the_default_agent(tmp_path):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", assignee="alpha")
    make_card(board.store, "RE-2")
    draft.draft_add(board, "RE-1", "priority", "high")
    draft.draft_add(board, "RE-2", "note", "what about this")
    draft.submit(board)
    assert inbox_ids(board, "alpha") == ["RE-1#n1"] and inbox_ids(board, "claude") == ["RE-2#n1"]
    assert all(item.batch for item in board.store.read_inbox("alpha"))


def test_agent_writing_is_routed_as_before(tmp_path):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", assignee="alpha")
    board.note("RE-1", "progress", actor="beta")
    assert inbox_ids(board, "alpha") == [] and inbox_ids(board, "claude") == []
    board.note("RE-1", "which option?", kind="question", actor="beta")
    assert inbox_ids(board, "user") == ["RE-1#n2"] and inbox_ids(board, "alpha") == []


def test_person_question_follows_the_same_rule(tmp_path):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", assignee="alpha")
    make_card(board.store, "RE-2")
    board.note("RE-1", "why?", kind="question", actor="user")
    board.note("RE-2", "why?", kind="question", actor="user")
    assert inbox_ids(board, "alpha") == ["RE-1#n1"] and inbox_ids(board, "claude") == ["RE-2#n1"]


def test_needs_human_still_agrees_with_routing(tmp_path):
    board = routed_board(tmp_path)
    make_card(board.store, "RE-1", assignee="alpha")
    board.note("RE-1", "which one?", kind="question", actor="alpha")
    board.note("RE-1", "and you, why?", kind="question", actor="user")
    card = board.show("RE-1")
    assert board.needs_human(card)
    assert inbox_ids(board, "user") == ["RE-1#n1"] and inbox_ids(board, "alpha") == ["RE-1#n2"]
    board.note("RE-1", "this one", kind="answer", to="n1", actor="user")
    assert not board.needs_human(board.show("RE-1"))


# -- 20.3 tackdown mcp without --as ---------------------------------------------------------------

from tackdown.mcp_server import NO_IDENTITY_TEXT, McpCore, client_agent_name  # noqa: E402


@pytest.mark.parametrize("raw, name", [
    ("claude-code", "claude"), ("codex-mcp-client", "codex"), ("opencode", "opencode"),
    ("gemini-cli-mcp-client", "gemini"), ("Claude Code", "claude"), ("my_agent-client", "my_agent"),
    ("cursor-vscode", "cursor-vscode"), ("Zed Agent", "zed"), ("goose.cli", "goose.cli"),
    ("mcp", "mcp"), ("x-code-cli-client", "x"),
])
def test_client_name_normalisation(raw, name):
    assert client_agent_name(raw) == name


@pytest.mark.parametrize("raw", [None, "", "-client", "none", "ALL", "!!!", "x" * 41, "-code-cli"])
def test_unusable_client_names(raw):
    assert client_agent_name(raw) is None


def test_core_identity_from_the_client_registers_once(tmp_path):
    board_dir = init_board(tmp_path / "p" / "tackdown").root
    core = McpCore(None, board_dir, env={}, cwd=tmp_path)
    assert not core.resolved and core.check() is None
    assert core.call("tackdown_status", {}) == (True, NO_IDENTITY_TEXT)
    core.identify("claude-code")
    assert core.resolved and core.actor == "claude"
    core.identify("codex-mcp-client")                     # resolved once, never changed
    assert core.actor == "claude"
    assert not core.call("tackdown_status", {})[0]
    assert Store(board_dir).read_config().agents == ["claude"]


def test_core_identity_without_a_client_name(tmp_path):
    core = McpCore(None, init_board(tmp_path / "p" / "tackdown").root, env={}, cwd=tmp_path)
    core.identify(None)
    assert core.call("tackdown_list", {}) == (True, NO_IDENTITY_TEXT)
    core.identify("claude-code")
    assert core.call("tackdown_list", {}) == (True, NO_IDENTITY_TEXT)


def test_core_client_name_equal_to_the_person_is_refused(tmp_path):
    board_dir = init_board(tmp_path / "p" / "tackdown", human="claude").root
    core = McpCore(None, board_dir, env={}, cwd=tmp_path)
    core.identify("claude-code")
    assert core.call("tackdown_list", {}) == (True, NO_IDENTITY_TEXT)
    assert Store(board_dir).read_config().agents == []


def test_core_identity_first_then_a_late_board(tmp_path):
    seen = []
    core = McpCore(None, None, env={}, cwd=tmp_path, on_resolved=seen.append)
    core.identify("codex-mcp-client")
    assert not core.resolve() and not core.resolved
    init_board(tmp_path / "tackdown")
    assert core.resolve() and core.actor == "codex"
    assert seen == [tmp_path / "tackdown"]
    assert Store(tmp_path / "tackdown").read_config().agents == ["codex"]


def test_core_late_board_then_identity(tmp_path):
    seen = []
    core = McpCore(None, None, env={}, cwd=tmp_path, on_resolved=seen.append)
    init_board(tmp_path / "tackdown")
    assert not core.resolve() and seen == [tmp_path / "tackdown"]   # board found, identity not yet known
    assert core.call("tackdown_status", {}) == (True, NO_IDENTITY_TEXT)
    core.identify("opencode")
    assert core.resolved and core.actor == "opencode" and seen == [tmp_path / "tackdown"]


# -- names with digits and dots can be mentioned (follows from the 20.2 name rule) -----------------

from tackdown.mentions import find_mentions, near_misses  # noqa: E402


@pytest.mark.parametrize("text, found", [
    ("ask @gpt-5.1 please", ["gpt-5.1"]), ("@2bot, look", ["2bot"]), ("see @gpt-5.1.", ["gpt-5.1"]),
    ("@gpt-5.1/x", []), ("@user.name", []), ("@user.", ["user"]), ("@1234 is a number", []),
])
def test_names_with_digits_and_dots_are_mentions(text, found):
    assert find_mentions(text, ["user", "gpt-5.1", "2bot"]) == found


def test_number_words_get_no_near_miss_warning():
    assert near_misses("@2024 and @1bot", ["user", "2bot"]) == [("1bot", "2bot")]
