"""Card links: front matter, validation, add/edit, show, check (design section 15.3)."""

import pytest

from conftest import board_problems
from tackdown import files, links
from tackdown.errors import BadRequest, BoardError
from tackdown.ops import run_op


@pytest.fixture
def repo(board):
    root = board.store.root.parent
    (root / "docs").mkdir()
    (root / "docs" / "plan.md").write_text("# Plan\n")
    (root / "shots").mkdir()
    (root / "shots" / "export.png").write_bytes(b"\x89PNG\r\n")
    return root


def test_repo_root_is_the_git_top_level_or_the_board_parent(tmp_path):
    board_dir = tmp_path / "proj" / "tackdown"
    board_dir.mkdir(parents=True)
    assert links.repo_root(board_dir) == tmp_path / "proj"
    (tmp_path / ".git").mkdir()
    assert links.repo_root(board_dir) == tmp_path
    (board_dir.parent / ".git").write_text("gitdir: elsewhere\n")
    assert links.repo_root(board_dir) == tmp_path / "proj"


@pytest.mark.parametrize("value", [
    "docs/plan.md", "shots/export.png", "README", "a.b/c_d-e+f~g.txt", "docs/100%.md",
    "http://example.org", "https://example.org/a/b?q=1&r=2#frag", "HTTPS://Example.org/x",
])
def test_valid_links(value):
    assert links.link_problem(value) is None


@pytest.mark.parametrize("value, needle", [
    ("/etc/passwd", "absolute"), ("~/notes.md", "~"), ("~user/x", "~"),
    ("../secret.md", ".."), ("docs/../../x", ".."), (".git/config", ".git"), ("sub/.GIT/HEAD", ".git"),
    ("docs//plan.md", "empty"), ("./docs/plan.md", "'.'"), ("docs/", "empty"),
    ("javascript:alert(1)", "http"), ("file:///etc/passwd", "http"), ("C:/x", "http"),
    ("ftp://host/x", "http"), ("https://", "host"), ("http:///x", "host"),
    ("docs/a b.md", "spaces"), ("a,b", "commas"), ("x]", "brackets"), ('x"y', "quotes"),
    ("docs\\plan.md", "backslash"), ("dócs.md", "ASCII"), ("", "empty"),
])
def test_invalid_links_name_the_rule(value, needle):
    problem = links.link_problem(value)
    assert problem is not None and needle in problem and "\n" not in problem


def test_kind_from_extension():
    assert [links.kind(v) for v in ("a.PNG", "a.jpg", "a.jpeg", "a.gif", "a.webp", "a.svg")] == ["image"] * 6
    assert [links.kind(v) for v in ("a.md", "a.markdown", "a.txt")] == ["text"] * 3
    assert [links.kind(v) for v in ("a.pdf", "Makefile", "https://x.org/a.png")] == ["other"] * 3


def test_links_round_trip_through_the_card_file(store):
    from conftest import make_card
    make_card(store, "TD-1", links=["docs/plan.md", "https://example.org/a?b=1&c=2#d"])
    text = (store.root / "cards" / "TD-1.md").read_text()
    assert "links: [docs/plan.md, https://example.org/a?b=1&c=2#d]\n" in text
    assert store.read_card("TD-1").links == ["docs/plan.md", "https://example.org/a?b=1&c=2#d"]


def test_links_key_follows_labels_in_write_order(store):
    from conftest import make_card
    make_card(store, "TD-1", labels=["ui"], links=["docs/plan.md"])
    text = (store.root / "cards" / "TD-1.md").read_text()
    assert text.index("labels:") < text.index("links:")


def test_other_lists_keep_the_narrow_item_grammar():
    with pytest.raises(BoardError, match="invalid list item"):
        files.parse_card("---\nid: TD-1\ntitle: \"x\"\ntype: task\nstate: todo\nlabels: [a/b]\n---\n",
                         "cards/TD-1.md")
    card = files.parse_card("---\nid: TD-1\ntitle: \"x\"\ntype: task\nstate: todo\n"
                            "links: [docs/a.md, https://x.org/?a=1]\n---\n", "cards/TD-1.md")
    assert card.links == ["docs/a.md", "https://x.org/?a=1"]


def test_add_and_edit_take_links_and_warn_on_missing_paths(board, repo):
    r = board.add("x", links=["docs/plan.md", "docs/missing.md", "https://example.org"], actor="claude")
    assert r.card.links == ["docs/plan.md", "docs/missing.md", "https://example.org"]
    assert r.warnings == ["link docs/missing.md does not exist in the repository"]
    r = board.edit(r.card.id, links=["shots/export.png", "shots/export.png"], actor="claude")
    assert r.card.links == ["shots/export.png"] and r.warnings == []
    assert board.edit(r.card.id, links=[], actor="claude").card.links == []
    assert board.show(r.card.id).links == []


def test_invalid_link_is_refused_and_nothing_is_written(board, repo):
    c = board.add("x", links=["docs/plan.md"], actor="claude").card
    before = (board.store.root / "cards" / f"{c.id}.md").read_text()
    with pytest.raises(BadRequest, match=r"invalid link '\.\./x'.*\.\."):
        board.edit(c.id, links=["docs/plan.md", "../x"], title="new", actor="claude")
    with pytest.raises(BadRequest, match="http:// and https://"):
        board.add("y", links=["javascript:alert(1)"], actor="claude")
    assert (board.store.root / "cards" / f"{c.id}.md").read_text() == before
    assert board.store.card_ids() == [c.id]


def test_ops_links_comma_separated_and_none_clears(board, repo):
    data, text = run_op(board, "add", {"title": "x", "links": "docs/plan.md, https://example.org"}, "claude")
    assert data["card"]["links"] == ["docs/plan.md", "https://example.org"]
    data, _ = run_op(board, "edit", {"id": "TD-1", "links": "none"}, "claude")
    assert data["card"]["links"] == []
    data, text = run_op(board, "edit", {"id": "TD-1", "links": "docs/nope.md"}, "claude")
    assert "Warning: link docs/nope.md does not exist in the repository" in text
    with pytest.raises(BadRequest, match="invalid link"):
        run_op(board, "edit", {"id": "TD-1", "links": "docs/a b.md"}, "claude")


def test_show_lists_links(board, repo):
    board.add("x", links=["docs/plan.md", "https://example.org"], actor="claude")
    _, text = run_op(board, "show", {"id": "TD-1"}, None)
    assert "Links: docs/plan.md, https://example.org" in text.splitlines()


def test_edit_nothing_to_change_names_links(board):
    board.add("x", actor="claude")
    with pytest.raises(BadRequest, match="links"):
        board.edit("TD-1", actor="claude")


def test_check_reports_invalid_and_missing_links(board, repo):
    from conftest import make_card
    make_card(board.store, "TD-1", links=["docs/plan.md", "docs/gone.md", "https://x.org"])
    make_card(board.store, "TD-2", links=[".git/config"])
    found = [(p.level, p.path, p.message) for p in board_problems(board)]
    assert found == [
        ("error", "cards/TD-2.md", "line 7: invalid link '.git/config': a path may not point inside .git"),
        ("warning", "cards/TD-1.md", "link docs/gone.md does not exist in the repository"),
    ]


def test_markdown_targets_are_relative_links_only():
    text = ("See [plan](docs/plan.md) and ![shot](shots/a%20b.png \"title\") and [site](https://x.org)\n"
            "and [anchor](#top), [abs](/etc/passwd), [up](../x.md), [frag](docs/c.md#part) "
            "and `[code](docs/secret.md)`\n```\n[fenced](docs/fenced.md)\n```\n")
    assert links.markdown_targets(text) == ["docs/plan.md", "shots/a b.png", "docs/c.md"]


_HEAD = "---\nid: TD-1\ntitle: \"x\"\ntype: task\nstate: todo\n"


@pytest.mark.parametrize("line, needle", [
    ('links: "docs/a\\nb.md"', "links may not contain spaces"),
    ('links: "docs/a b.md"', "links may not contain spaces"),
    ("links: [../secret.md]", "'..'"),
    ("links: [.git/config]", ".git"),
    ("links: /etc/passwd", "absolute"),
    ('links: "dócs.md"', "ASCII"),
])
def test_hand_written_bad_link_is_a_parse_error_with_file_and_line(line, needle):
    with pytest.raises(BoardError) as error:
        files.parse_card(_HEAD + "priority: high\n" + line + "\n---\n", "cards/TD-1.md")
    assert error.value.path == "cards/TD-1.md" and error.value.line == 7
    assert "invalid link" in error.value.message and needle in error.value.message
    assert str(error.value).startswith("cards/TD-1.md:7: invalid link")


def test_hand_written_bad_link_is_reported_by_check_and_named_by_operations(board):
    (board.store.root / "cards" / "TD-1.md").write_text(_HEAD + 'links: "a\\nb"\n---\n')
    found = [(p.level, p.path, p.message) for p in board_problems(board)]
    assert found == [("error", "cards/TD-1.md", "line 6: invalid link 'a\\nb': links may not contain spaces or line breaks")]
    for call in (lambda: board.show("TD-1"), lambda: board.edit("TD-1", title="y", actor="claude"),
                 lambda: board.note("TD-1", "hi", actor="claude")):
        with pytest.raises(BoardError, match="cards/TD-1.md:6"):
            call()
