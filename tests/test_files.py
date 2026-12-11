import pytest

from tackdown import files
from tackdown.errors import BoardError
from tackdown.model import Card, InboxItem, Note

CARD_TEXT = """\
---
id: TD-17
title: "Validate the config file on load"
type: bug
state: verify
priority: high
assignee: alpha
milestone: M5
parent: TD-3
labels: [config, cli]
created: 2026-12-06T14:00:00Z
updated: 2026-12-06T15:10:00Z
---
Description in Markdown. The first paragraph is the summary shown on the
expanded card.

## Next

One or two lines: the next step.

## Notes

### n1 2026-12-06T14:02:00Z alpha question
Should an unknown key be an error?

### n2 2026-12-06T15:10:00Z user answer n1
No, a warning. @beta please confirm.

### n3 2026-12-06T15:10:00Z user change
priority normal -> high
"""

BOARD_TEXT = """\
---
name: "Demo"
prefix: TD
human: user
agents: [claude, codex, alpha, beta]
default_agent: claude
commit: off
---
Free text headline shown at the top of the page: readiness, current focus,
blockers.
"""

MILESTONE_TEXT = """\
---
id: M5
title: "M5: cleanup and shared UI"
state: active
order: 20
---
Optional description.
"""


def test_parse_card_fields_sections_and_notes():
    c = files.parse_card(CARD_TEXT, "cards/TD-17.md")
    assert (c.id, c.type, c.state, c.priority, c.assignee, c.milestone, c.parent) == \
           ("TD-17", "bug", "verify", "high", "alpha", "M5", "TD-3")
    assert c.labels == ["config", "cli"]
    assert c.summary.startswith("Description in Markdown.")
    assert c.next == "One or two lines: the next step."
    assert [(n.id, n.author, n.kind, n.ref) for n in c.notes] == \
           [("n1", "alpha", "question", None), ("n2", "user", "answer", "n1"), ("n3", "user", "change", None)]
    assert c.notes[2].text == "priority normal -> high"
    assert c.open_questions() == [] and c.next_note_id() == "n4"


def test_open_questions_and_next_note_id():
    c = files.parse_card(CARD_TEXT, "x")
    c.notes = c.notes[:1]
    assert [n.id for n in c.open_questions()] == ["n1"]
    assert c.next_note_id() == "n2"
    assert Card(id="A-1", title="t", type="task", state="todo").next_note_id() == "n1"


def test_card_round_trip_is_byte_stable():
    assert files.emit_card(files.parse_card(CARD_TEXT, "x")) == CARD_TEXT


HOSTILE = "---\n## Notes\n### n9 2026-12-06T14:02:00Z user note\n# heading\n\\# already escaped\nplain"


def test_structure_lookalikes_in_text_round_trip():
    c = Card(id="A-1", title="t", type="task", state="todo", body=HOSTILE, next=HOSTILE,
             notes=[Note("n1", "2026-12-06T14:02:00Z", "user", "note", None, HOSTILE)])
    back = files.parse_card(files.emit_card(c), "x")
    assert back.body == HOSTILE and back.next == HOSTILE
    assert len(back.notes) == 1 and back.notes[0].text == HOSTILE


def test_escape_text():
    assert files.escape_text("# a\n\\# b\n---\n\\---\nx # y") == "\\# a\n\\\\# b\n\\---\n\\\\---\nx # y"
    assert files.unescape_text(files.escape_text(HOSTILE)) == HOSTILE


def test_unknown_front_matter_keys_survive():
    c = files.parse_card(CARD_TEXT.replace("type: bug", "type: bug\nestimate: 3"), "x")
    assert c.extra == {"estimate": "3"} and "estimate: 3" in files.emit_card(c)


@pytest.mark.parametrize("old,new", [("type: bug", "type: story"), ("state: verify", "state: doing"),
                                     ("priority: high", "priority: top"), ("id: TD-17\n", "")])
def test_invalid_card_reports_file(old, new):
    with pytest.raises(BoardError) as e:
        files.parse_card(CARD_TEXT.replace(old, new), "cards/TD-17.md")
    assert e.value.path == "cards/TD-17.md"


def test_unmatched_note_heading_is_error():
    with pytest.raises(BoardError) as e:
        files.parse_card(CARD_TEXT + "\n### oops\ntext\n", "cards/TD-17.md")
    assert e.value.path == "cards/TD-17.md"


def test_board_and_milestone_round_trip():
    b = files.parse_board(BOARD_TEXT, "board.md")
    assert b.names == ["user", "claude", "codex", "alpha", "beta"] and b.commit == "off"
    assert files.emit_board(b) == BOARD_TEXT
    m = files.parse_milestone(MILESTONE_TEXT, "milestones/M5.md")
    assert (m.id, m.state, m.order) == ("M5", "active", 20)
    assert files.emit_milestone(m) == MILESTONE_TEXT


def test_invalid_milestone_reports_file():
    for old, new in [("state: active", "state: open"), ("order: 20", "order: x"), ("id: M5\n", "")]:
        with pytest.raises(BoardError) as e:
            files.parse_milestone(MILESTONE_TEXT.replace(old, new), "milestones/M5.md")
        assert e.value.path == "milestones/M5.md"


def test_inbox_round_trip():
    line = "- TD-17#n3 2026-12-06T15:10:00Z user batch change: priority normal -> high\n"
    items = files.parse_inbox(line, "inbox/alpha.md")
    assert items == [InboxItem("TD-17#n3", "2026-12-06T15:10:00Z", "user", True, "change: priority normal -> high")]
    assert items[0].card == "TD-17" and items[0].note == "n3"
    assert files.emit_inbox(items) == line
    assert files.parse_inbox("", "x") == []


def test_error_text_names_the_file():
    with pytest.raises(BoardError) as e:
        files.parse_card(CARD_TEXT.replace("type: bug", "type: story"), "cards/TD-17.md")
    assert str(e.value).startswith("cards/TD-17.md: invalid type 'story'")


def test_bad_note_heading_reports_line():
    text = CARD_TEXT + "\n### oops\ntext\n"
    line = text.split("\n").index("### oops") + 1
    with pytest.raises(BoardError) as e:
        files.parse_card(text, "cards/TD-17.md")
    assert str(e.value).startswith(f"cards/TD-17.md:{line}: ")


def test_malformed_inbox_line_reports_file_and_line():
    good = "- TD-17#n3 2026-12-06T15:10:00Z user - note: x\n"
    with pytest.raises(BoardError) as e:
        files.parse_inbox(good + "garbage\n", "inbox/alpha.md")
    assert str(e.value).startswith("inbox/alpha.md:2: ")
