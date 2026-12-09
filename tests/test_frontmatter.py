import pytest
from tackdown import frontmatter as fm
from tackdown.errors import BadRequest, BoardError

DOC = '---\nid: TD-17\ntitle: "Scope: the \\"config\\" loader"\nlabels: [config, cli]\ncreated: 2026-12-06T14:00:00Z\n---\nBody line\n'


def test_parse_scalars_lists_and_body():
    meta, body = fm.parse(DOC)
    assert meta == {"id": "TD-17", "title": 'Scope: the "config" loader',
                    "labels": ["config", "cli"], "created": "2026-12-06T14:00:00Z"}
    assert body == "Body line\n"


def test_emit_fixed_order_quotes_and_unknown_keys_last():
    text = fm.emit({"zeta": "1", "title": "a: b", "id": "TD-1", "labels": [], "owner": None},
                   "Body\n", order=["id", "title", "owner", "labels"], quoted=["title"])
    assert text == '---\nid: TD-1\ntitle: "a: b"\nzeta: 1\n---\nBody\n'


@pytest.mark.parametrize("title", ['He said "hi"', "a: b # c", "naïve café 🚀", "[x]", " lead", "trail ", "- dash", ""])
def test_round_trip_awkward_titles(title):
    meta, _ = fm.parse(fm.emit({"title": title}, "", order=["title"], quoted=["title"]))
    assert meta.get("title", "") == title


def test_body_may_contain_dashes_line():
    meta, body = fm.parse("---\nid: A-1\n---\none\n---\ntwo\n")
    assert body == "one\n---\ntwo\n"


def test_crlf_input_is_accepted():
    meta, body = fm.parse("---\r\nid: A-1\r\n---\r\nBody\r\n")
    assert meta == {"id": "A-1"} and body == "Body\n"


@pytest.mark.parametrize("bad,line", [("id: A-1\n", 1), ("---\nid A-1\n---\n", 2),
                                      ("---\nid: A-1\n  nested: x\n---\n", 3), ("---\nid: A-1\n", 1),
                                      ("---\nlabels: [a, [b]]\n---\n", 2), ("---\nID: x\n---\n", 2)])
def test_violations_report_source_and_line(bad, line):
    with pytest.raises(BoardError) as e:
        fm.parse(bad, source="cards/A-1.md")
    assert e.value.path == "cards/A-1.md" and e.value.line == line


def test_duplicate_key_is_a_violation():
    with pytest.raises(BoardError) as e:
        fm.parse("---\nid: A-1\nid: A-2\n---\n", source="x.md")
    assert e.value.line == 3


def test_error_str_includes_path_and_line():
    with pytest.raises(BoardError) as e:
        fm.parse("id: A-1\n", source="cards/A-1.md")
    assert str(e.value).startswith("cards/A-1.md:1: ")


def test_malformed_quoted_string_is_a_violation():
    with pytest.raises(BoardError) as e:
        fm.parse('---\ntitle: "open\n---\n')
    assert e.value.line == 2


def test_empty_list_value_parses_and_bad_list_item_on_emit_is_bad_request():
    assert fm.parse("---\nlabels: []\n---\n")[0] == {"labels": []}
    with pytest.raises(BadRequest):
        fm.emit({"labels": ["ok", "not ok"]}, "", order=["labels"])


def test_emit_quotes_plain_unsafe_scalars_and_uses_lf():
    text = fm.emit({"note": "a: b", "x": "line\nbreak"}, "", order=[])
    assert text == '---\nnote: "a: b"\nx: "line\\nbreak"\n---\n'
    assert "\r" not in text


def test_emit_lists_inline():
    assert fm.emit({"labels": ["a", "b"]}, "", order=["labels"]) == "---\nlabels: [a, b]\n---\n"
