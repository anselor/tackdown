import http.client
import json
import threading

import pytest

from tackdown.registry import project_name

from tackdown.server import SoloProjects, make_server

NAME = "td"
P = f"/p/{NAME}"     # every project route is under the project's prefix

BOARD_KEYS = {"version", "project", "board", "counts", "percent", "milestones", "no_milestone", "cards", "inbox", "views",
              "draft", "problems"}
BOARD_INFO_KEYS = {"name", "human", "agents", "summary"}
MILESTONE_KEYS = {"id", "title", "state", "order", "counts", "total", "percent", "epics"}
EPIC_KEYS = {"id", "title", "state", "counts", "total", "percent"}
CARD_KEYS = {"id", "title", "type", "state", "priority", "assignee", "milestone", "parent", "labels",
             "updated", "summary", "next", "needs_you", "open_questions"}
DETAIL_KEYS = CARD_KEYS | {"created", "body", "notes", "links"}
NOTE_KEYS = {"id", "time", "author", "kind", "ref", "text", "open"}
ITEM_KEYS = {"id", "card", "note", "time", "sender", "batch", "summary"}
DRAFT_KEYS = {"id", "card", "action", "value", "to", "warnings"}


@pytest.fixture
def api(store):
    server = make_server(SoloProjects(store.root, NAME), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]

    def call(method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        send = {"Content-Type": "application/json"} if method != "GET" else {}
        send.update(headers or {})
        data = body if isinstance(body, str) else (json.dumps(body) if body is not None else None)
        conn.request(method, P + path, body=data, headers=send)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        if response.getheader("Content-Type", "").startswith("application/json") and raw:
            return response.status, json.loads(raw)
        return response.status, raw

    yield call
    server.shutdown()
    server.server_close()


@pytest.fixture
def seeded(board):
    board.milestone_add("M5", "Release 5", state="active")
    board.milestone_add("M6", "Release 6")
    board.add("Epic one", "epic", milestone="M5", actor="claude")                       # TD-1
    board.add("Child", "feature", milestone="M5", parent="TD-1", assignee="alpha", actor="claude")  # TD-2
    board.add("Question card", actor="claude")                                          # TD-3
    board.note("TD-3", "Which port?", kind="question", actor="claude")                  # n1, to human
    board.add("Plain", actor="claude")                                                  # TD-4
    return board


def test_index_page(api):
    s, raw = api("GET", "/")
    assert s == 200 and b"<title>tackdown</title>" in raw


def test_board_payload(api, seeded):
    s, d = api("GET", "/api/board")
    assert s == 200 and set(d) == BOARD_KEYS
    assert set(d["board"]) == BOARD_INFO_KEYS and d["board"]["human"] == "user"
    assert d["board"]["agents"] == ["claude", "alpha", "beta"]
    assert [m["id"] for m in d["milestones"]] == ["M5", "M6"]
    assert set(d["milestones"][0]) == MILESTONE_KEYS
    assert set(d["milestones"][0]["epics"][0]) == EPIC_KEYS
    assert d["milestones"][0]["epics"][0]["id"] == "TD-1"
    assert {c["id"] for c in d["cards"]} == {"TD-1", "TD-2", "TD-3", "TD-4"}
    assert all(set(c) == CARD_KEYS for c in d["cards"])
    q = next(c for c in d["cards"] if c["id"] == "TD-3")
    assert q["needs_you"] is True and q["open_questions"] == 1 and "notes" not in q
    plain = next(c for c in d["cards"] if c["id"] == "TD-4")
    assert plain["needs_you"] is False and plain["open_questions"] == 0
    assert d["problems"] == [] and d["draft"] == []


def test_board_inbox_items(api, seeded):
    seeded.note("TD-2", "ping @alpha", actor="user")
    d = api("GET", "/api/board")[1]
    assert [i["id"] for i in d["inbox"]["human"]] == ["TD-3#n1"]
    item = d["inbox"]["human"][0]
    assert set(item) == ITEM_KEYS
    assert item["card"] == "TD-3" and item["note"] == "n1" and item["sender"] == "claude"
    assert item["batch"] is False
    unacked = d["inbox"]["unacked"]
    assert len(unacked) == 1 and set(unacked[0]) == ITEM_KEYS | {"recipient"}
    assert unacked[0]["recipient"] == "alpha" and unacked[0]["sender"] == "user"


def test_board_draft_carries_warnings(api, seeded):
    api("POST", "/api/draft", {"card": "TD-2", "action": "note", "value": "hello @alphar"})
    api("POST", "/api/draft", {"card": "TD-2", "action": "priority", "value": "high"})
    d = api("GET", "/api/board")[1]
    assert all(set(x) == DRAFT_KEYS for x in d["draft"])
    assert d["draft"][0]["warnings"] and d["draft"][1]["warnings"] == []


def test_version_changes_after_write(api, board):
    v = api("GET", "/api/version")[1]["version"]
    board.add("x", actor="claude")
    assert api("GET", "/api/version")[1]["version"] != v


def test_card_detail_marks_open_questions(api, seeded):
    seeded.note("TD-3", "Second?", kind="question", actor="claude")        # n2
    seeded.note("TD-3", "8765", kind="answer", to="n1", actor="user")      # n3
    s, d = api("GET", "/api/card/td-3")
    assert s == 200 and set(d) == DETAIL_KEYS and d["id"] == "TD-3"
    assert all(set(n) == NOTE_KEYS for n in d["notes"])
    flags = {n["id"]: n["open"] for n in d["notes"]}
    assert flags == {"n1": False, "n2": True, "n3": False}
    assert d["needs_you"] is True and d["open_questions"] == 1


def test_draft_crud_then_submit(api, seeded):
    s, d = api("POST", "/api/draft", {"card": "td-4", "action": "priority", "value": "high"})
    assert s == 201 and d["id"] == "d1" and d["card"] == "TD-4" and d["warnings"] == []
    s, d = api("POST", "/api/draft", {"card": "TD-3", "action": "answer", "value": "x", "to": "n1"})
    assert s == 201 and d["to"] == "n1"
    s, d = api("PUT", "/api/draft/D2", {"value": "8765"})
    assert s == 200 and d["value"] == "8765"
    s, d = api("POST", "/api/draft", {"card": "TD-4", "action": "note", "value": "drop me"})
    assert api("DELETE", "/api/draft/d3")[0] == 204
    s, d = api("GET", "/api/draft")
    assert s == 200 and [x["id"] for x in d] == ["d1", "d2"]
    s, d = api("POST", "/api/submit")
    assert s == 200 and d["applied"] == ["d1", "d2"] and d["skipped"] == [] and d["time"].endswith("Z")
    assert seeded.show("TD-4").priority == "high"
    assert seeded.show("TD-3").open_questions() == []
    assert seeded.show("TD-4").notes[-1].author == "user"
    assert api("GET", "/api/draft")[1] == []


def test_submit_conflict_is_409_with_reasons(api, seeded):
    api("POST", "/api/draft", {"card": "TD-4", "action": "priority", "value": "high"})
    api("POST", "/api/draft", {"card": "TD-3", "action": "answer", "value": "late", "to": "n1"})
    seeded.note("TD-3", "answered elsewhere", kind="answer", to="n1", actor="claude")
    s, d = api("POST", "/api/submit")
    assert s == 409 and set(d) == {"failed"}
    assert d["failed"][0]["id"] == "d2" and "already answered" in d["failed"][0]["reason"]
    assert seeded.show("TD-4").priority == "normal"
    assert len(api("GET", "/api/draft")[1]) == 2


def test_submit_empty_queue_is_400(api, seeded):
    s, d = api("POST", "/api/submit")
    assert s == 400 and "queue is empty" in d["error"]


def test_ack_acts_as_human(api, seeded):
    seeded.note("TD-2", "ping @alpha", actor="user")
    seeded.note("TD-2", "to claude", kind="note", actor="alpha")
    s, d = api("POST", "/api/ack", {"items": ["TD-3#n1", "TD-9#n1"]})
    assert s == 200 and d == {"removed": ["TD-3#n1"], "missing": ["TD-9#n1"], "warnings": []}
    assert seeded.store.read_inbox("user") == []
    assert [i.sender for i in seeded.store.read_inbox("alpha")] == ["user"]
    seeded.note("TD-3", "another", kind="question", actor="claude")
    s, d = api("POST", "/api/ack", {"items": "all"})
    assert s == 200 and d["removed"] == ["TD-3#n2"]


def test_ack_rejects_bad_items(api, seeded):
    assert api("POST", "/api/ack", {"items": 5})[0] == 400
    assert api("POST", "/api/ack", {})[0] == 400


@pytest.mark.parametrize("method,path,body,status", [
    ("GET", "/api/card/TD-999", None, 404),
    ("GET", "/api/card/bad", None, 400),
    ("POST", "/api/draft", {"card": "TD-1", "action": "bogus", "value": "x"}, 400),
    ("POST", "/api/draft", {"card": "TD-999", "action": "note", "value": "x"}, 404),
    ("POST", "/api/draft", {"card": "TD-1", "action": "note"}, 400),
    ("POST", "/api/draft", [1], 400),
    ("PUT", "/api/draft/d9", {"value": "x"}, 404),
    ("DELETE", "/api/draft/zz", None, 400),
    ("GET", "/api/nope", None, 404),
    ("POST", "/api/draft", "not json", 400),
])
def test_errors_are_json_one_line(api, board, method, path, body, status):
    board.add("one", actor="claude")
    s, d = api(method, path, body)
    assert s == status and "\n" not in d["error"] and d["error"]


def test_foreign_host_header_is_refused(api):
    assert api("GET", "/api/board", headers={"Host": "evil.example"})[0] == 403
    assert api("GET", "/api/board", headers={"Host": "evil.example:80"})[0] == 403
    assert api("GET", "/api/version", headers={"Host": "localhost:8765"})[0] == 200
    assert api("GET", "/api/version", headers={"Host": "[::1]:8765"})[0] == 200


def test_write_without_json_content_type_is_refused(api, board):
    assert api("POST", "/api/submit", headers={"Content-Type": "text/plain"})[0] == 415
    assert api("DELETE", "/api/draft/d1", headers={"Content-Type": "text/plain"})[0] == 415


def test_oversized_body_is_refused(api, board):
    s, d = api("POST", "/api/draft", "{}", headers={"Content-Length": "1000001"})
    assert s == 413 and "\n" not in d["error"]


def test_path_traversal_is_not_served(api):
    assert api("GET", "/../board.md")[0] == 404
    assert api("GET", "/api/card/..%2F..%2Fboard")[0] in (400, 404)
    assert api("GET", "/index.html")[0] == 404


def test_responses_are_not_cached(store):
    server = make_server(SoloProjects(store.root, NAME), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    conn.request("GET", P + "/api/version")
    response = conn.getresponse()
    response.read()
    assert response.getheader("Cache-Control") == "no-store"
    conn.close()
    server.shutdown()
    server.server_close()


def test_broken_card_file_does_not_break_board(api, board, store):
    board.add("ok", actor="claude")
    (store.root / "cards" / "TD-50.md").write_text("<<<<<<<")
    s, d = api("GET", "/api/board")
    assert s == 200 and any("TD-50.md" in p for p in d["problems"])
    assert [c["id"] for c in d["cards"]] == ["TD-1"]


def _needs_you_cases(board):
    board.add("Asks agent", actor="claude")                                         # TD-1
    board.note("TD-1", "@alpha which port?", kind="question", actor="claude")
    board.add("Asks human", actor="claude")                                         # TD-2
    board.note("TD-2", "@user which port?", kind="question", actor="claude")
    board.add("Answered", actor="claude")                                           # TD-3
    board.note("TD-3", "Which port?", kind="question", actor="claude")
    board.note("TD-3", "8765", kind="answer", to="n1", actor="user")
    board.add("Unaddressed", actor="claude")                                        # TD-4
    board.note("TD-4", "Which port?", kind="question", actor="claude")
    return {"TD-1": False, "TD-2": True, "TD-3": False, "TD-4": True}


def test_needs_you_rules_agree_between_board_and_card(api, board):
    expected = _needs_you_cases(board)
    listed = {c["id"]: c["needs_you"] for c in api("GET", "/api/board")[1]["cards"]}
    assert listed == expected
    for card_id, flag in expected.items():
        assert api("GET", f"/api/card/{card_id}")[1]["needs_you"] is flag


def test_needs_human_accepts_a_loaded_config(board):
    expected = _needs_you_cases(board)
    config = board.store.read_config()
    assert {i: board.needs_human(board.show(i), config) for i in expected} == expected


def test_board_payload_reads_version_before_data(store, monkeypatch):
    from tackdown.board import Board
    from tackdown.store import Store
    order = []
    real_version, real_cards = Store.version, Store.read_cards
    monkeypatch.setattr(Store, "version", lambda self: (order.append("version"), real_version(self))[1])
    monkeypatch.setattr(Store, "read_cards", lambda self: (order.append("cards"), real_cards(self))[1])
    reads = []
    real_config = Store.read_config
    monkeypatch.setattr(Store, "read_config", lambda self: (reads.append(1), real_config(self))[1])
    from tackdown.server import _board_payload
    _board_payload(Board(store.root), SoloProjects(store.root, NAME).project, 1)
    assert order == ["version", "cards"] and len(reads) == 1


def test_draft_card_must_match_the_id_pattern(api, board):
    s, d = api("POST", "/api/draft", {"card": "../x", "action": "note", "value": "x"})
    assert s == 400 and "\n" not in d["error"]


def test_put_with_malformed_json_is_400(api, seeded):
    api("POST", "/api/draft", {"card": "TD-4", "action": "note", "value": "x"})
    assert api("PUT", "/api/draft/d1", "{oops")[0] == 400


def test_delete_unknown_draft_is_404(api, seeded):
    s, d = api("DELETE", "/api/draft/d7")
    assert s == 404 and "\n" not in d["error"]


@pytest.mark.parametrize("error", ["board", "generic"])
def test_handler_failure_is_one_line_500_and_server_keeps_serving(api, board, monkeypatch, capsys, error):
    from tackdown import server
    from tackdown.errors import BoardError

    def broken(*_args):
        raise BoardError("bad\nfile", "cards/TD-1.md") if error == "board" else RuntimeError("boom")

    monkeypatch.setattr(server, "_board_payload", broken)
    s, d = api("GET", "/api/board")
    assert s == 500 and "\n" not in d["error"]
    monkeypatch.undo()
    assert api("GET", "/api/version")[0] == 200
    if error == "generic":
        assert "RuntimeError: boom" in capsys.readouterr().err


def test_host_check_is_skipped_on_a_non_loopback_bind(store):
    server = make_server(SoloProjects(store.root, NAME), host="0.0.0.0", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    conn.request("GET", P + "/api/version", headers={"Host": "evil.example"})
    response = conn.getresponse()
    response.read()
    conn.close()
    server.shutdown()
    server.server_close()
    assert response.status == 200


@pytest.mark.parametrize("host,notice", [("127.0.0.1", False), ("0.0.0.0", True)])
def test_run_prints_url_and_stops_on_interrupt(store, monkeypatch, capsys, host, notice):
    from http.server import ThreadingHTTPServer
    from tackdown import server

    def interrupt(self, *args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", interrupt)
    server.run_solo(store.root, host, 0)
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("tackdown: serving Test at http://127.0.0.1:") and out[0].endswith("/")
    assert f"/p/{project_name(store.root)}/" in out[0]
    assert (len(out) == 2 and "no access control" in out[1]) is notice
    assert len(out) == (2 if notice else 1)


def test_unread_body_closes_the_connection(store):
    server = make_server(SoloProjects(store.root, NAME), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    conn.request("POST", P + "/api/submit", body="{}", headers={"Content-Type": "text/plain"})
    response = conn.getresponse()
    response.read()
    assert response.status == 415 and response.getheader("Connection") == "close"
    conn.close()
    server.shutdown()
    server.server_close()


def test_not_found_is_a_bad_request():
    from tackdown.errors import BadRequest, NotFound
    assert issubclass(NotFound, BadRequest) and NotFound.exit_code == 2


def test_malformed_draft_is_409_and_the_board_still_loads(api, seeded):
    (seeded.store.root / ".draft.json").write_text('[{"id": "d1"}]', encoding="utf-8")
    s, d = api("GET", "/api/board")
    assert s == 200 and d["draft"] == [] and any(".draft.json" in p for p in d["problems"])
    for method, path, body in [("GET", "/api/draft", None), ("POST", "/api/submit", {}),
                               ("POST", "/api/draft", {"card": "TD-4", "action": "note", "value": "x"})]:
        s, d = api(method, path, body)
        assert s == 409 and d["error"].startswith(".draft.json: item 1: ") and "\n" not in d["error"]


def test_submit_returns_commit_warnings(api, seeded, monkeypatch):
    from tackdown.board import Board

    monkeypatch.setattr(Board, "_after_write", lambda self, message: "commit failed: hook")
    assert api("POST", "/api/draft", {"card": "TD-4", "action": "priority", "value": "high"})[0] == 201
    s, d = api("POST", "/api/submit", {})
    assert s == 200 and d["warnings"] == ["commit failed: hook"]


def test_board_lists_epics_without_milestone(api, seeded):
    seeded.add("Loose epic", "epic", actor="claude")                                    # TD-5
    seeded.add("Loose child", parent="TD-5", actor="claude")
    s, d = api("GET", "/api/board")
    assert s == 200 and [(e["id"], e["total"]) for e in d["no_milestone"]] == [("TD-5", 1)]
    assert set(d["no_milestone"][0]) == EPIC_KEYS


def test_board_percent_uses_the_server_rounding(api, board):
    ids = [board.add(f"c{i}", actor="claude").card.id for i in range(8)]
    board.edit(ids[0], state="done", actor="claude")
    s, d = api("GET", "/api/board")
    assert s == 200 and d["percent"] == round(12.5) == 12


def test_ack_returns_warnings(api, seeded, monkeypatch):
    from tackdown.board import AckResult, Board
    monkeypatch.setattr(Board, "ack", lambda self, items, actor: AckResult(["TD-3#n1"], [], ["git commit failed"]))
    s, d = api("POST", "/api/ack", {"items": ["TD-3#n1"]})
    assert s == 200 and d["warnings"] == ["git commit failed"]


@pytest.mark.parametrize("method", ["PATCH", "OPTIONS", "TRACE", "PROPFIND"])
def test_other_methods_get_json_405(api, method):
    conn_headers = {}
    s, d = api(method, "/api/board", None, conn_headers)
    assert s == 405 and d == {"error": f"method not allowed: {method}"}


def test_405_has_allow_header_and_head_has_no_body(store):
    server = make_server(SoloProjects(store.root, NAME), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for method in ("PATCH", "HEAD"):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            conn.request(method, P + "/api/board")
            response = conn.getresponse()
            raw = response.read()
            assert response.status == 405
            assert response.getheader("Allow") == "GET, POST, PUT, DELETE"
            assert response.getheader("Content-Type", "").startswith("application/json")
            assert (raw == b"") == (method == "HEAD")
            conn.close()
    finally:
        server.shutdown()
        server.server_close()


# -- card links and /files/ (design section 15.3) ----------------------------------------

LINK_KEYS = {"value", "url", "href", "exists", "kind"}


@pytest.fixture
def linked(board):
    root = board.store.root.parent
    (root / "docs").mkdir()
    (root / "docs" / "plan.md").write_text("# Plan\n\nShip it.\n")
    (root / "docs" / "from-body.txt").write_text("body target\n")
    (root / "docs" / "from-note.md").write_text("note target\n")
    (root / "docs" / "from-next.md").write_text("next target\n")
    (root / "docs" / "not-linked.md").write_text("private\n")
    (root / "shots").mkdir()
    (root / "shots" / "export.png").write_bytes(b"\x89PNG\r\n\x1a\nDATA")
    (root / "shots" / "page.html").write_text("<script>alert(1)</script>")
    (root / "outside.txt").write_text("outside the docs dir but inside the root\n")
    board.add("Links", links=["docs/plan.md", "shots/export.png", "shots/page.html", "docs/missing.md",
                              "https://example.org/a?b=1"],
              body="See [body](docs/from-body.txt) and `[code](docs/not-linked.md)`.", actor="claude")
    board.edit("TD-1", next="Read [next](docs/from-next.md#top)", actor="claude")
    board.note("TD-1", "Also ![shot](docs/from-note.md \"t\")", actor="claude")
    return root


def test_card_payload_links(api, linked):
    s, d = api("GET", "/api/card/TD-1")
    assert s == 200 and set(d) == DETAIL_KEYS
    assert all(set(link) == LINK_KEYS for link in d["links"])
    assert d["links"] == [
        {"value": "docs/plan.md", "url": False, "href": "/p/td/files/docs/plan.md", "exists": True, "kind": "text"},
        {"value": "shots/export.png", "url": False, "href": "/p/td/files/shots/export.png", "exists": True,
         "kind": "image"},
        {"value": "shots/page.html", "url": False, "href": "/p/td/files/shots/page.html", "exists": True,
         "kind": "other"},
        {"value": "docs/missing.md", "url": False, "href": None, "exists": False, "kind": "text"},
        {"value": "https://example.org/a?b=1", "url": True, "href": "https://example.org/a?b=1",
         "exists": None, "kind": "other"},
    ]


@pytest.fixture
def raw_get(store):
    server = make_server(SoloProjects(store.root, NAME), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]

    def get(path):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("GET", P + path, skip_accept_encoding=True)
        conn.endheaders()
        response = conn.getresponse()
        body = response.read()
        headers = {k.lower(): v for k, v in response.getheaders()}
        conn.close()
        return response.status, headers, body

    yield get
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("path, body, kind", [
    ("/files/docs/plan.md", b"# Plan\n\nShip it.\n", "text/markdown; charset=utf-8"),
    ("/files/shots/export.png", b"\x89PNG\r\n\x1a\nDATA", "image/png"),
    ("/files/shots/page.html", b"<script>alert(1)</script>", "text/html; charset=utf-8"),
    ("/files/docs/from-body.txt", b"body target\n", "text/plain; charset=utf-8"),
    ("/files/docs/from-note.md", b"note target\n", "text/markdown; charset=utf-8"),
    ("/files/docs/from-next.md", b"next target\n", "text/markdown; charset=utf-8"),
    ("/files/docs/%70lan.md", b"# Plan\n\nShip it.\n", "text/markdown; charset=utf-8"),
])
def test_files_serves_linked_files_with_safe_headers(raw_get, linked, path, body, kind):
    status, headers, data = raw_get(path)
    assert (status, data) == (200, body)
    assert headers["content-type"] == kind
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-security-policy"] == "sandbox"
    assert headers["content-length"] == str(len(body))


@pytest.mark.parametrize("path", [
    "/files/docs/not-linked.md",          # exists, not linked (only inside a code span)
    "/files/outside.txt",                 # exists, not linked
    "/files/docs/missing.md",             # linked, missing
    "/files/docs",                        # a directory
    "/files/",
    "/files/../tackdown/board.md",
    "/files/docs/../outside.txt",
    "/files/docs/%2E%2E/outside.txt",
    "/files/docs%2Fplan.md",              # encoded separator
    "/files/docs%5Cplan.md",              # encoded backslash
    "/files/docs/plan.md%00",
    "/files/docs//plan.md",
    "/files/./docs/plan.md",
    "/files/docs/plan.md/",
    "/files/%ff%fe",
    "/files/https://example.org/a",
    "/files/tackdown/cards/TD-1.md",
])
def test_files_refuses_everything_else_with_404(raw_get, linked, path):
    status, headers, data = raw_get(path)
    assert status == 404 and json.loads(data)["error"]


def test_files_refuses_symlinks_leaving_the_root_and_into_git(raw_get, board, tmp_path_factory):
    root = board.store.root.parent
    secret = tmp_path_factory.mktemp("elsewhere") / "secret.txt"
    secret.write_text("secret\n")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")
    (root / "docs").mkdir()
    (root / "docs" / "secret.txt").symlink_to(secret)
    (root / "docs" / "git-config").symlink_to(root / ".git" / "config")
    (root / "docs" / "ok.txt").write_text("ok\n")
    (root / "docs" / "ok-link.txt").symlink_to(root / "docs" / "ok.txt")
    board.add("x", links=["docs/secret.txt", "docs/git-config", "docs/ok-link.txt"], actor="claude")
    from conftest import make_card
    make_card(board.store, "TD-9", links=[".git/config"])
    assert raw_get("/files/docs/secret.txt")[0] == 404
    assert raw_get("/files/docs/git-config")[0] == 404
    assert raw_get("/files/.git/config")[0] == 404
    assert raw_get("/files/docs/ok-link.txt")[:3:2] == (200, b"ok\n")


def test_files_refuses_a_file_over_the_size_limit(raw_get, board):
    from tackdown.links import MAX_FILE_BYTES
    root = board.store.root.parent
    with open(root / "big.bin", "wb") as handle:
        handle.truncate(MAX_FILE_BYTES + 1)
    with open(root / "edge.bin", "wb") as handle:
        handle.truncate(MAX_FILE_BYTES)
    board.add("x", links=["big.bin"], actor="claude")
    assert raw_get("/files/big.bin")[0] == 404
    board.edit("TD-1", links=["edge.bin"], actor="claude")
    status, headers, _ = raw_get("/files/edge.bin")
    assert status == 200 and headers["content-length"] == str(MAX_FILE_BYTES)
    assert headers["content-type"] == "application/octet-stream"


def test_files_only_answers_get(api, linked):
    assert api("POST", "/files/docs/plan.md", {})[0] == 404


# -- saved views (design section 15.4) -------------------------------------------------


def test_board_payload_has_views(api, board):
    assert api("GET", "/api/board")[1]["views"] == []
    body = {"views": [{"name": "Release bugs", "filters": {"milestone": "M5", "type": "bug", "group": "epic"}}]}
    s, d = api("PUT", "/api/views", body)
    assert (s, d) == (200, {"views": body["views"], "warnings": []})
    assert api("GET", "/api/board")[1]["views"] == body["views"]
    assert (board.store.root / "views.json").is_file()


def test_put_views_replaces_the_list(api, board):
    api("PUT", "/api/views", {"views": [{"name": "A", "filters": {}}, {"name": "B", "filters": {}}]})
    s, d = api("PUT", "/api/views", {"views": [{"name": "C", "filters": {"assignee": "alpha"}}]})
    assert s == 200 and [v["name"] for v in d["views"]] == ["C"]
    assert [v["name"] for v in api("GET", "/api/board")[1]["views"]] == ["C"]


@pytest.mark.parametrize("body, needle", [
    ({}, "views must be a JSON list"),
    ({"views": {"name": "x"}}, "views must be a JSON list"),
    ({"views": [], "extra": 1}, "unknown key 'extra': use views"),
    ({"views": [{"name": "x", "filters": {"state": "todo"}}]}, "unknown filter 'state'"),
    ({"views": [{"name": "", "filters": {}}]}, "1 to 40 characters"),
    ("[]", "request body must be a JSON object"),
    ("{", "request body is not valid JSON"),
])
def test_put_views_errors_are_400_one_line(api, board, body, needle):
    api("PUT", "/api/views", {"views": [{"name": "Kept", "filters": {}}]})
    s, d = api("PUT", "/api/views", body)
    assert s == 400 and needle in d["error"] and "\n" not in d["error"]
    assert [v["name"] for v in api("GET", "/api/board")[1]["views"]] == ["Kept"]


def test_put_views_content_type_and_size_rules(api, board):
    assert api("PUT", "/api/views", {"views": []}, headers={"Content-Type": "text/plain"})[0] == 415
    assert api("PUT", "/api/views", "{}", headers={"Content-Length": "1000001"})[0] == 413
    assert api("GET", "/api/views")[0] == 404 and api("POST", "/api/views", {"views": []})[0] == 404


def test_damaged_views_file_is_a_problem_not_a_failure(api, board):
    (board.store.root / "views.json").write_text("not json")
    s, d = api("GET", "/api/board")
    assert s == 200 and d["views"] == [] and any("views.json" in p for p in d["problems"])
