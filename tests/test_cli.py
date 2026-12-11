import json
import os
import subprocess
import sys
import time
from pathlib import Path

from tackdown.cli import main
from tackdown.ops import OPS


def test_init_then_round_trip(tmp_path, capsys):
    d = str(tmp_path / "tackdown")
    assert main(["init", "--dir", d, "--name", "Demo", "--prefix", "DM",
                 "--agents", "claude,alpha", "--default-agent", "claude"]) == 0
    assert d in capsys.readouterr().out
    assert main(["--dir", d, "--as", "alpha", "add", "Fix the thing", "--type", "bug"]) == 0
    assert "Created DM-1" in capsys.readouterr().out
    assert main(["--dir", d, "edit", "dm-1", "--state", "active", "--as", "alpha"]) == 0
    capsys.readouterr()
    assert main(["--dir", d, "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["cards"][0]["state"] == "active"


def test_init_defaults_to_local_directory(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--name", "Demo", "--prefix", "DM", "--agents", "claude",
                 "--default-agent", "claude"]) == 0
    assert (tmp_path / "tackdown" / "board.md").exists()
    assert "tackdown" in capsys.readouterr().out


def test_global_options_before_or_after_command(cli_dir, capsys):
    assert main(["--as", "alpha", "--dir", cli_dir, "add", "one"]) == 0
    assert main(["add", "two", "--as", "alpha", "--dir", cli_dir]) == 0
    capsys.readouterr()
    assert main(["list", "--dir", cli_dir, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 2


def test_bad_request_exit_2_one_line_on_stderr(cli_dir, capsys):
    assert main(["--dir", cli_dir, "--as", "alpha", "edit", "DM-9", "--state", "active"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and err.count("\n") == 1


def test_missing_identity_exit_2(cli_dir, capsys, monkeypatch):
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    assert main(["--dir", cli_dir, "add", "x"]) == 2 and "--as" in capsys.readouterr().err


def test_identity_from_environment(cli_dir, monkeypatch):
    monkeypatch.setenv("TACKDOWN_AGENT", "alpha")
    assert main(["--dir", cli_dir, "add", "x"]) == 0


def test_no_board_exit_1(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TACKDOWN_DIR", raising=False)
    assert main(["status"]) == 1 and "tackdown init" in capsys.readouterr().err


def test_check_exit_codes(cli_dir, capsys):
    assert main(["--dir", cli_dir, "check"]) == 0
    assert capsys.readouterr().out == ("warning: board.md: agent claude has no assigned card, has written no note and has no inbox items\n"
                                       "warning: board.md: agent alpha has no assigned card, has written no note and has no inbox items\n")
    assert main(["init", "--dir", str(Path(cli_dir).parent / "other" / "tackdown")]) == 0
    capsys.readouterr()
    assert main(["--dir", str(Path(cli_dir).parent / "other" / "tackdown"), "check"]) == 0
    assert capsys.readouterr().out == "No problems found.\n"
    (Path(cli_dir) / "cards" / "DM-5.md").write_text("garbage")
    assert main(["--dir", cli_dir, "check"]) == 1
    out = capsys.readouterr().out
    assert "DM-5.md" in out and out.startswith("error: ")


def test_status_wait_returns_when_inbox_empty(cli_dir):
    start = time.monotonic()
    assert main(["--dir", cli_dir, "--as", "alpha", "status", "--wait", "0.3"]) == 0
    assert time.monotonic() - start < 1


def test_status_wait_without_identity_is_bad_request(cli_dir, capsys, monkeypatch):
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    assert main(["--dir", cli_dir, "status", "--wait", "0.1"]) == 2
    assert "--as" in capsys.readouterr().err


def test_status_wait_returns_early_when_item_arrives(cli_dir):
    assert main(["--dir", cli_dir, "--as", "claude", "add", "x"]) == 0
    assert main(["--dir", cli_dir, "--as", "claude", "note", "DM-1", "@alpha look"]) == 0
    start = time.monotonic()
    assert main(["--dir", cli_dir, "--as", "alpha", "status", "--wait", "5"]) == 0
    assert time.monotonic() - start < 2


def test_guide_is_short_and_names_every_operation(capsys):
    assert main(["guide"]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 40 and all(f"`{o.name}`" in out for o in OPS)


def test_guide_ownership_sentence_matches_edit_behaviour(board, store, capsys):
    from conftest import make_card
    make_card(store, "TD-1")
    make_card(store, "TD-2", assignee="claude")
    assert main(["guide"]) == 0
    assert "If the card has no assignee, state=active assigns it to you." in capsys.readouterr().out
    assert board.edit("TD-1", state="active", actor="alpha").card.assignee == "alpha"
    assert board.edit("TD-2", state="active", actor="alpha").card.assignee == "claude"


def test_milestone_commands(cli_dir, capsys):
    assert main(["--dir", cli_dir, "milestone", "add", "M5", "Cleanup", "--state", "active"]) == 0
    assert main(["--dir", cli_dir, "milestone", "edit", "M5", "--title", "Cleanup 2", "--order", "5"]) == 0
    assert main(["--dir", cli_dir, "milestone", "edit", "M5", "--state", "bogus"]) == 2
    assert main(["--dir", cli_dir, "milestone", "edit", "M5", "--order", "x"]) == 2


def test_missing_argument_exit_2(cli_dir):
    assert main(["--dir", cli_dir, "--as", "alpha", "note"]) == 2


def test_mcp_starts_without_identity(cli_dir, capsys, monkeypatch):
    from tackdown import cli, mcp_server

    calls = []
    monkeypatch.delenv("TACKDOWN_AGENT", raising=False)
    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(cli, "_start_page_server", lambda d: None)
    assert main(["--dir", cli_dir, "mcp"]) == 0 and calls[0][1] is None
    assert capsys.readouterr().err == ""


def test_python_dash_m(cli_dir):
    out = subprocess.run([sys.executable, "-m", "tackdown", "--dir", cli_dir, "status"],
                         capture_output=True, text=True)
    assert out.returncode == 0


def _one_line_error(capsys, argv):
    assert main(argv) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and err.count("\n") == 1
    return err


def test_usage_errors_are_one_line(cli_dir, capsys):
    assert main(["--dir", cli_dir, "--as", "alpha", "add", "x"]) == 0
    capsys.readouterr()
    _one_line_error(capsys, ["--dir", cli_dir, "--as", "alpha", "note"])
    _one_line_error(capsys, ["--dir", cli_dir, "frobnicate"])
    _one_line_error(capsys, ["--dir", cli_dir, "serve", "--port", "abc"])
    err = _one_line_error(capsys, ["--dir", cli_dir, "--as", "alpha", "edit", "DM-1", "--state", "bogus"])
    assert "todo" in err


def test_help_exits_0(capsys):
    assert main(["--help"]) == 0
    assert "usage" in capsys.readouterr().out


def test_later_global_option_wins(cli_dir, capsys):
    assert main(["--as", "claude", "--dir", cli_dir, "add", "x"]) == 0
    assert main(["--as", "claude", "--dir", cli_dir, "note", "DM-1", "hi", "--as", "alpha"]) == 0
    capsys.readouterr()
    assert main(["--dir", cli_dir, "show", "DM-1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["card"]["notes"][0]["author"] == "alpha"


def test_json_output_is_one_document(tmp_path, capsys):
    d = str(tmp_path / "tackdown")
    assert main(["init", "--dir", d, "--name", "Demo", "--prefix", "DM", "--json"]) == 0
    assert "path" in json.loads(capsys.readouterr().out)
    assert main(["--dir", d, "check", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main(["--dir", d, "milestone", "add", "M5", "Cleanup", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "M5"


def test_guide_uses_board_human_name(tmp_path, capsys, monkeypatch):
    d = str(tmp_path / "tackdown")
    assert main(["init", "--dir", d, "--name", "Demo", "--prefix", "DM", "--agents", "claude",
                 "--default-agent", "claude", "--human", "eric"]) == 0
    capsys.readouterr()
    assert main(["--dir", d, "guide"]) == 0
    out = capsys.readouterr().out
    assert "@eric" in out and "{human}" not in out


def test_guide_without_board_uses_user(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TACKDOWN_DIR", raising=False)
    assert main(["guide"]) == 0
    out = capsys.readouterr().out
    assert "@user" in out and "{human}" not in out


def test_skill_prints_the_skill_file_without_a_board(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    src = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-m", "tackdown", "skill"], capture_output=True,
                          env={**os.environ, "PYTHONPATH": str(src / "src")})
    assert done.returncode == 0
    assert done.stdout == (src / "skills/tackdown/SKILL.md").read_bytes()
