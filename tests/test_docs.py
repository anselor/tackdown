import re
from pathlib import Path

from tackdown import files, frontmatter
from tackdown.ops import OPS

ROOT = Path(__file__).resolve().parent.parent
_FENCE = re.compile(r"^Example: (\S+)\n\n```\n(.*?)\n```$", re.DOTALL | re.MULTILINE)


def _parser(path: str):
    if path == "board.md":
        return files.parse_board
    if path.startswith("milestones/"):
        return files.parse_milestone
    if path.startswith("cards/"):
        return files.parse_card
    if path.startswith("inbox/"):
        return files.parse_inbox
    raise AssertionError(f"no parser for example path {path}")


def test_skill_has_front_matter_and_every_operation():
    meta, body = frontmatter.parse((ROOT / "skills/tackdown/SKILL.md").read_text(encoding="utf-8"))
    assert meta["name"] == "tackdown" and meta["description"]
    assert all(f"`{o.name}`" in body for o in OPS)
    assert all(f"`tackdown_{o.name}`" in body for o in OPS)
    assert "{human}" not in body


def test_format_examples_parse():
    text = (ROOT / "docs/format.md").read_text(encoding="utf-8")
    examples = _FENCE.findall(text)
    assert [path for path, _ in examples] == ["board.md", "milestones/M1.md", "cards/TD-17.md", "inbox/alpha.md"]
    for path, block in examples:
        _parser(path)(block + "\n", path)
    front_blocks = re.findall(r"```\n(---\n.*?)\n```", text, re.DOTALL)
    assert len(front_blocks) == 3


def test_format_card_example_values():
    text = (ROOT / "docs/format.md").read_text(encoding="utf-8")
    block = dict(_FENCE.findall(text))["cards/TD-17.md"]
    card = files.parse_card(block + "\n", "cards/TD-17.md")
    assert card.body.splitlines()[3] == "# This line starts with a hash and is stored with a backslash."
    assert [n.kind for n in card.notes] == ["question", "answer", "change"]
    assert card.notes[1].ref == "n1"


def _user_docs() -> str:
    return "\n".join((ROOT / name).read_text(encoding="utf-8")
                     for name in ("README.md", "docs/cli.md", "docs/mcp.md", "docs/page.md"))


def test_readme_is_short_and_links_the_other_docs():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 120
    for name in ("docs/cli.md", "docs/mcp.md", "docs/page.md", "docs/format.md", "docs/api.md",
                 "docs/releasing.md", "evals/README.md", "docs/img/board.png", "docs/img/tour.gif"):
        assert name in text and (ROOT / name).is_file(), name
    for needle in ("tackdown init", "tackdown mcp --as", "tackdown skill", "tackdown serve --detach",
                   "http://127.0.0.1:8737/", "claude mcp add", "codex mcp add", "opencode mcp add"):
        assert needle in text, needle


def test_readme_hook_recipe_and_commands_exist():
    text = _user_docs()
    for needle in ("tackdown init", "tackdown serve", "tackdown mcp --as", "UserPromptSubmit",
                   "tackdown status --as", "tackdown check", "tackdown guide", "TACKDOWN_AGENT",
                   "tackboard", "mcp>=2.3", "uv sync", "uv run pytest -q"):
        assert needle in text, needle
    assert all(f"`{o.name}`" in text for o in OPS)


def test_skill_body_starts_with_guide_text():
    _, body = frontmatter.parse((ROOT / "skills/tackdown/SKILL.md").read_text(encoding="utf-8"))
    guide = (ROOT / "src/tackdown/guide.md").read_text(encoding="utf-8").replace("{human}", "user")
    assert body.lstrip("\n").startswith(guide)


def _api_doc() -> str:
    return (ROOT / "docs/api.md").read_text(encoding="utf-8")


def test_api_doc_names_every_board_method():
    from tackdown.board import Board

    names = [n for n, f in vars(Board).items()
             if not n.startswith("_") and callable(getattr(f, "__func__", f))]
    assert {"show", "status", "list", "check", "add", "edit", "note", "ack",
            "milestone_add", "milestone_edit"} <= set(names)
    text = _api_doc()
    assert [n for n in names if f"Board.{n}(" not in text] == []


def test_api_doc_names_every_route_and_operation():
    source = (ROOT / "src/tackdown/server.py").read_text(encoding="utf-8")
    routes = set(re.findall(r'"(/api/[a-z]+)"', source))
    routes |= {f"/api/{name}" for name in re.findall(r'\["", "api", "([a-z]+)"\]', source)}
    assert {"/api/board", "/api/card", "/api/draft", "/api/submit", "/api/ack", "/api/version"} <= routes
    text = _api_doc()
    assert [r for r in sorted(routes) if r not in text] == []
    headings = re.findall(r"^### [\d.]+ (.+)$", text, re.MULTILINE)
    for name in [o.name for o in OPS] + ["check", "milestone add", "milestone edit"]:
        assert any(f"`{name}`" in h for h in headings), name


def test_api_doc_names_every_draft_function():
    import inspect

    from tackdown import draft

    public = [n for n, f in vars(draft).items()
              if inspect.isfunction(f) and f.__module__ == draft.__name__ and not n.startswith("_")]
    assert {"draft_add", "submit"} <= set(public)
    text = _api_doc()
    assert [n for n in public if f"`{n}(" not in text] == []


def test_readme_links_api_doc():
    assert "docs/api.md" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_docs_cover_card_links_and_the_files_route():
    api, readme, fmt = _api_doc(), _user_docs(), (ROOT / "docs/format.md").read_text(encoding="utf-8")
    assert "`/files/<path>`" in api and "/files/" in readme
    assert "| `links` |" in fmt and "### 5.4 Links" in fmt
    for key in ("`value`", "`url`", "`href`", "`exists`", "`kind`"):
        assert f"| {key} |" in api, key
    assert all(o in api for o in ("nosniff", "Content-Security-Policy", "20,000,000"))
    card = files.parse_card(dict(_FENCE.findall(fmt))["cards/TD-17.md"] + "\n", "cards/TD-17.md")
    assert card.links == ["docs/config-errors.md", "https://example.org/config-spec"]


def test_docs_cover_saved_views():
    import json as _json

    from tackdown import views

    api, fmt = _api_doc(), (ROOT / "docs/format.md").read_text(encoding="utf-8")
    assert "| `views` | array of View |" in api and "### 2.11 `PUT /api/views`" in api
    assert "views.json" in fmt and "`views.json`" in _user_docs()
    assert all(f"`{key}`" in fmt for key in views.FILTER_KEYS)
    example = re.search(r"Example:\n\n```\n(\[.*?\])\n```", fmt, re.DOTALL).group(1)
    assert views.validate(_json.loads(example))
