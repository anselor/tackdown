"""The shared page server: routes, health, stop and the serve/mcp commands (design section 16)."""

import contextlib
import http.client
import json
import os
import signal
import socket
import threading
import time
from pathlib import Path

import pytest

import tackdown
from tackdown import registry as registries
from tackdown import server as servers
from tackdown.cli import main
from tackdown.registry import Registry
from tackdown.server import RegistryProjects, make_server
from tackdown.store import init_board


def _board(parent: Path, name: str | None = None) -> Path:
    root = parent / "tackdown"
    init_board(root, name=name or parent.name.capitalize(), prefix="TD", agents=["claude", "alpha"],
               default_agent="claude")
    return root


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    send = {"Content-Type": "application/json"} if method != "GET" else {}
    send.update(headers or {})
    conn.request(method, path, body=body, headers=send)
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    if response.getheader("Content-Type", "").startswith("application/json") and raw:
        return response.status, json.loads(raw), response
    return response.status, raw, response


@pytest.fixture
def boards(tmp_path):
    return _board(tmp_path / "alpha"), _board(tmp_path / "beta")


@pytest.fixture
def shared():
    """A registry-backed server in a thread, with a token, on a free port."""
    registry = Registry()
    server = make_server(RegistryProjects(registry), port=0)
    server.token = "secret-token"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    yield registry, port, lambda *a, **k: _call(port, *a, **k), thread
    server.shutdown()
    server.server_close()


# -- routes ------------------------------------------------------------------------------

def test_root_with_no_projects_says_so(shared):
    _, _, call, _ = shared
    s, raw, _ = call("GET", "/")
    assert s == 200 and b"No projects are registered" in raw


def test_root_redirects_to_the_only_project(shared, boards):
    registry, _, call, _ = shared
    registry.register(boards[0])
    s, _, response = call("GET", "/")
    assert s == 302 and response.getheader("Location") == "/p/alpha/"


def test_root_lists_projects_with_board_name_directory_and_counts(shared, boards):
    registry, _, call, _ = shared
    for b in boards:
        registry.register(b)
    tackdown.Board(boards[0]).add("One", actor="claude")
    s, raw, response = call("GET", "/")
    page = raw.decode()
    assert s == 200 and response.getheader("Content-Type").startswith("text/html")
    assert '<a href="/p/alpha/">alpha</a>' in page and '<a href="/p/beta/">beta</a>' in page
    assert "<td>Alpha</td>" in page and str(boards[0].resolve()) in page
    assert "todo 1 active 0 blocked 0 verify 0 done 0" in page


def test_root_escapes_board_text(shared, tmp_path):
    registry, _, call, _ = shared
    registry.register(_board(tmp_path / "one", name="<b>x</b>"))
    registry.register(_board(tmp_path / "two"))
    page = call("GET", "/")[1].decode()
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;" in page


def test_project_routes_are_under_the_prefix(shared, boards):
    registry, _, call, _ = shared
    for b in boards:
        registry.register(b)
    s, raw, _ = call("GET", "/p/alpha/")
    assert s == 200 and b"<title>tackdown</title>" in raw
    s, d, _ = call("GET", "/p/beta/api/board")
    assert s == 200 and d["board"]["name"] == "Beta" and d["project"] == {"name": "beta", "served": 2, "checkouts": []}
    s, d, _ = call("POST", "/p/alpha/api/draft", json.dumps({"card": "TD-1", "action": "note", "value": "x"}))
    assert s == 404 and "TD-1" in d["error"]          # reached the project's board, which has no TD-1


def test_project_without_final_slash_redirects(shared, boards):
    registry, _, call, _ = shared
    registry.register(boards[0])
    s, _, response = call("GET", "/p/alpha?x=1")
    assert s == 301 and response.getheader("Location") == "/p/alpha/?x=1"


@pytest.mark.parametrize("path", ["/p/nope/api/board", "/p/nope/api/card/TD-1", "/api/board", "/api/nothing",
                                  "/files/x", "/p/", "/p/alpha/api/nothing"])
def test_unknown_names_and_old_routes_are_json_404(shared, boards, path):
    registry, _, call, _ = shared
    registry.register(boards[0])
    s, d, _ = call("GET", path)
    assert s == 404 and isinstance(d, dict) and d["error"] and "\n" not in d["error"]


def test_unknown_project_page_is_404_html(shared, boards):
    registry, _, call, _ = shared
    registry.register(boards[0])
    s, raw, response = call("GET", "/p/nope/")
    assert s == 404 and response.getheader("Content-Type").startswith("text/html")
    assert b"No project named <code>nope</code>" in raw and b'href="/"' in raw


def test_project_registered_later_is_served_without_restart(shared, boards):
    registry, _, call, _ = shared
    registry.register(boards[0])
    assert call("GET", "/p/beta/api/version")[0] == 404
    registry.register(boards[1])
    assert call("GET", "/p/beta/api/version")[0] == 200


def test_stale_project_is_not_served(shared, boards):
    registry, _, call, _ = shared
    for b in boards:
        registry.register(b)
    (boards[1] / "board.md").unlink()
    assert call("GET", "/p/beta/api/version")[0] == 404
    assert call("GET", "/api/server")[1]["projects"] == ["alpha"]


def test_files_hrefs_and_routes_are_under_the_prefix(shared, tmp_path):
    registry, _, call, _ = shared
    board_dir = _board(tmp_path / "repo")
    (tmp_path / "repo" / "notes.md").write_text("hello\n")
    tackdown.Board(board_dir).add("Linked", links=["notes.md"], actor="claude")
    registry.register(board_dir)
    s, d, _ = call("GET", "/p/repo/api/card/TD-1")
    assert s == 200 and d["links"][0]["href"] == "/p/repo/files/notes.md"
    s, raw, response = call("GET", "/p/repo/files/notes.md")
    assert s == 200 and raw == b"hello\n" and response.getheader("Content-Security-Policy") == "sandbox"
    assert call("GET", "/files/notes.md")[0] == 404


# -- health and stop ---------------------------------------------------------------------

def test_health_answers_version_pid_and_projects(shared, boards):
    registry, _, call, _ = shared
    registry.register(boards[0])
    s, d, _ = call("GET", "/api/server")
    assert s == 200 and d == {"tackdown": tackdown.__version__, "pid": os.getpid(), "projects": ["alpha"]}


@pytest.mark.parametrize("headers,status", [
    ({}, 403),
    ({"X-Tackdown-Token": "wrong"}, 403),
    ({"X-Tackdown-Token": "secret-token", "Host": "evil.example"}, 403),
    ({"X-Tackdown-Token": "secret-token", "Content-Type": "text/plain"}, 415),
])
def test_stop_refuses_wrong_token_host_and_content_type(shared, headers, status):
    _, _, call, thread = shared
    s, d, _ = call("POST", "/api/server/stop", headers=headers)
    assert s == status and "\n" not in d["error"]
    assert thread.is_alive() and call("GET", "/api/server")[0] == 200


def test_stop_with_the_right_token_shuts_down(shared):
    _, _, call, thread = shared
    s, d, _ = call("POST", "/api/server/stop", headers={"X-Tackdown-Token": "secret-token"})
    assert s == 200 and d == {"stopped": True}
    thread.join(5)
    assert not thread.is_alive()


def test_server_without_a_token_cannot_be_stopped(tmp_path):
    server = make_server(_board(tmp_path / "solo"), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        s, d, _ = _call(server.server_address[1], "POST", "/api/server/stop", headers={"X-Tackdown-Token": ""})
        assert s == 403
    finally:
        server.shutdown()
        server.server_close()


@contextlib.contextmanager
def _foreground(board_dir=None):
    """run_shared in a thread, as `tackdown serve` runs it, on a free port."""
    registry = Registry()
    project = registry.register(board_dir) if board_dir else None
    thread = threading.Thread(target=servers.run_shared, args=(registry, "127.0.0.1", 0, project), daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while registries.live_server(registry) is None:
        assert time.monotonic() < deadline and thread.is_alive()
        time.sleep(0.02)
    try:
        yield registry, registry.server()
    finally:
        if registries.live_server(registry):
            registries.stop_server(registry)
        thread.join(5)


def test_run_shared_records_and_clears_its_entry(boards, capsys):
    with _foreground(boards[0]) as (registry, entry):
        assert entry["pid"] == os.getpid() and entry["host"] == "127.0.0.1" and len(entry["token"]) >= 32
        assert entry["started"].endswith("Z") and registries.is_live(entry)
        assert registries.stop_server(registry) == entry
    assert registry.server() is None and not registries.is_live(entry)
    assert f"serving alpha at http://127.0.0.1:{entry['port']}/p/alpha/" in capsys.readouterr().out


def test_second_server_on_the_same_port_fails_to_bind(boards):
    with _foreground(boards[0]) as (registry, entry):
        with pytest.raises(tackdown.BoardError, match=f"cannot listen on 127.0.0.1:{entry['port']}"):
            servers.run_shared(registry, "127.0.0.1", entry["port"])
        assert registry.server() == entry


def test_dead_server_entry_is_not_live(boards):
    registry = Registry()
    entry = {"pid": os.getpid(), "host": "127.0.0.1", "port": _free_port(), "token": "t",
             "started": "2026-12-08T00:00:00Z"}
    registry.set_server(entry)
    assert registries.live_server(registry) is None and registries.stop_server(registry) is None


def test_live_check_needs_the_registry_pid(shared):
    _, port, _, _ = shared
    entry = {"pid": os.getpid() + 1, "host": "127.0.0.1", "port": port, "token": "t", "started": "x"}
    assert not registries.is_live(entry)
    assert registries.is_live({**entry, "pid": os.getpid()})


# -- commands ----------------------------------------------------------------------------

def test_serve_with_a_live_server_prints_the_url_and_exits(boards, capsys):
    with _foreground(boards[0]) as (registry, entry):
        capsys.readouterr()
        assert main(["--dir", str(boards[1]), "serve"]) == 0
        url = f"http://127.0.0.1:{entry['port']}/p/beta/"
        assert capsys.readouterr().out == f"Server running: {url}\n"
        assert [p.name for p in registry.projects()] == ["alpha", "beta"]
        assert _call(entry["port"], "GET", "/p/beta/api/version")[0] == 200


def test_serve_notes_unused_options_when_a_server_runs(boards, capsys):
    with _foreground(boards[0]) as (_, entry):
        capsys.readouterr()
        assert main(["--dir", str(boards[0]), "serve", "--port", str(entry["port"] + 1)]) == 0
        out = capsys.readouterr().out
        assert out.startswith(f"Server running: http://127.0.0.1:{entry['port']}/p/alpha/\n")
        assert f"already running on port {entry['port']}; --port and --host were not used" in out
        assert main(["--dir", str(boards[0]), "--json", "serve", "--port", str(entry["port"] + 1)]) == 0
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "were not used" in captured.err and captured.err.count("\n") == 1
        assert data == {"url": f"http://127.0.0.1:{entry['port']}/p/alpha/", "started": False,
                        "projects": [{"name": "alpha", "dir": str(boards[0].resolve()),
                                      "url": f"http://127.0.0.1:{entry['port']}/p/alpha/", "branch": None}]}


def test_status_and_stop_work_outside_a_project(tmp_path, boards, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TACKDOWN_DIR", raising=False)
    assert main(["serve", "--status"]) == 0
    assert capsys.readouterr().out == "No server is running.\nNo projects are registered.\n"
    assert main(["serve", "--stop"]) == 0
    assert capsys.readouterr().out == "No server is running.\n"
    with _foreground(boards[0]) as (registry, entry):
        capsys.readouterr()
        base = f"http://127.0.0.1:{entry['port']}/"
        assert main(["serve", "--status"]) == 0
        assert capsys.readouterr().out == (f"Server: {base} (pid {os.getpid()}, tackdown {tackdown.__version__})\n"
                                           f"Projects:\n"
                                           f"  alpha  {base}p/alpha/  {boards[0].resolve()}\n")
        assert main(["--json", "serve", "--stop"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data["url"] == base and data["stopped"] is True and data["started"] is False
        assert registries.live_server(registry) is None


def test_unregister(boards, capsys):
    Registry().register(boards[0])
    capsys.readouterr()
    assert main(["--dir", str(boards[0]), "serve", "--unregister"]) == 0
    assert capsys.readouterr().out == "Removed alpha from the registry.\n"
    assert main(["--dir", str(boards[0]), "serve", "--unregister"]) == 0
    assert capsys.readouterr().out == "This project is not registered.\n"
    assert Registry().projects() == []


def test_solo_needs_a_port_and_never_touches_the_registry(boards, capsys, monkeypatch, state_dir):
    from http.server import ThreadingHTTPServer

    assert main(["--dir", str(boards[0]), "serve", "--solo"]) == 2
    assert "--solo needs --port" in capsys.readouterr().err

    seen = {}

    def serve_once(self, *args, **kwargs):
        seen["projects"] = [p.name for p in self.projects.projects()]
        raise KeyboardInterrupt

    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", serve_once)
    assert main(["--dir", str(boards[0]), "serve", "--solo", "--port", "0"]) == 0
    assert seen["projects"] == ["alpha"]
    assert "/p/alpha/" in capsys.readouterr().out
    assert list(state_dir.iterdir()) == []


def test_solo_serves_the_same_routes(boards):
    server = make_server(servers.SoloProjects(boards[0]), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        assert _call(port, "GET", "/")[2].getheader("Location") == "/p/alpha/"
        assert _call(port, "GET", "/p/alpha/api/board")[1]["project"] == {"name": "alpha", "served": 1, "checkouts": []}
        assert _call(port, "GET", "/api/server")[1]["projects"] == ["alpha"]
    finally:
        server.shutdown()
        server.server_close()


def test_mcp_serve_failure_is_one_stderr_line_and_mcp_starts(boards, capsys, monkeypatch, tmp_path):
    from tackdown import mcp_server

    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setenv("TACKDOWN_STATE_DIR", str(blocker))
    started = []
    monkeypatch.setattr(mcp_server, "serve", lambda board_dir, actor, sdk, **options: started.append(actor))
    assert main(["--dir", str(boards[0]), "--as", "alpha", "mcp", "--serve"]) == 0
    out, err = capsys.readouterr()
    assert started == ["alpha"] and out == ""
    assert err.startswith("tackdown: page server not started: ") and err.count("\n") == 1


@pytest.fixture
def spawned(monkeypatch):
    """Record the detached children a test starts; stop and kill only those afterwards."""
    children = []
    real = registries._spawn

    def spawn(command, **options):
        child = real(command, **options)
        children.append(child)
        return child

    monkeypatch.setattr(registries, "_spawn", spawn)
    yield children
    with contextlib.suppress(Exception):
        registries.stop_server(Registry())
    for child in children:
        if child.poll() is None:
            os.kill(child.pid, signal.SIGTERM)
        with contextlib.suppress(Exception):
            child.wait(10)


def test_mcp_serve_port_in_use_fails_fast_and_is_non_fatal(boards, capsys, monkeypatch, state_dir, spawned):
    from tackdown import mcp_server

    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        monkeypatch.setattr(registries, "DEFAULT_PORT", other.getsockname()[1])
        monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: None)
        begun = time.monotonic()
        assert main(["--dir", str(boards[0]), "--as", "alpha", "mcp", "--serve"]) == 0
        elapsed = time.monotonic() - begun
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1 and "exited at start" in err and "server.log" in err
    assert elapsed < registries.START_TIMEOUT - 1          # did not wait out the full start timeout
    assert "cannot listen on" in (state_dir / "server.log").read_text()
    assert len(spawned) == 1 and spawned[0].returncode not in (None, 0)
    assert registries._DETACHED == []                      # the exited child was collected


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_server_log_is_owner_only(boards, spawned, state_dir):
    registries.start_detached(Registry(), "127.0.0.1", 0)
    assert (state_dir / "server.log").stat().st_mode & 0o777 == 0o600


def test_mcp_serve_starts_a_detached_server(boards, capsys, monkeypatch, spawned):
    from tackdown import mcp_server

    monkeypatch.setattr(registries, "DEFAULT_PORT", 0)        # the server binds any free port
    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: None)
    assert main(["--dir", str(boards[0]), "--as", "alpha", "mcp", "--serve"]) == 0
    out, err = capsys.readouterr()
    assert out == "" and err == ""
    entry = registries.live_server(Registry())
    assert entry["port"] != 0 and entry["pid"] == spawned[0].pid != os.getpid()
    assert _call(entry["port"], "GET", "/p/alpha/api/version")[0] == 200


def test_detach_end_to_end(boards, capsys, state_dir, spawned):
    assert main(["--dir", str(boards[0]), "--json", "serve", "--detach", "--port", "0"]) == 0
    data = json.loads(capsys.readouterr().out)
    entry = Registry().server()
    port = entry["port"]
    url = f"http://127.0.0.1:{port}/p/alpha/"
    assert data["started"] is True and data["url"] == url
    assert entry["pid"] == spawned[0].pid != os.getpid() and spawned[0].poll() is None
    s, raw, _ = _call(port, "GET", "/p/alpha/")
    assert s == 200 and b"<title>tackdown</title>" in raw

    assert main(["--dir", str(boards[1]), "serve", "--detach"]) == 0
    assert capsys.readouterr().out == f"Server running: http://127.0.0.1:{port}/p/beta/\n"
    assert _call(port, "GET", "/api/server")[1]["projects"] == ["alpha", "beta"]
    assert len(spawned) == 1

    assert main(["serve", "--stop"]) == 0
    assert capsys.readouterr().out == f"Stopped the server at http://127.0.0.1:{port}/\n"
    spawned[0].wait(5)
    assert Registry().server() is None
    assert f"page server at http://127.0.0.1:{port}/" in (state_dir / "server.log").read_text()


def test_two_starters_racing_share_one_server(boards, spawned):
    port = _free_port()     # both starters need the same fixed port; a rare flake if it is taken meanwhile
    results, errors = [], []

    def start():
        try:
            results.append(registries.start_detached(Registry(), "127.0.0.1", port))
        except Exception as error:      # reported below
            errors.append(error)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert errors == [] and len(results) == 2 and results[0] == results[1]
    deadline = time.monotonic() + 5
    while sum(p.poll() is None for p in spawned) != 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(spawned) == 2 and sum(p.poll() is None for p in spawned) == 1
    assert next(p for p in spawned if p.poll() is None).pid == results[0]["pid"]


# -- fix round 1 -------------------------------------------------------------------------

def test_lost_server_entry_is_written_again_by_the_server(boards):
    with _foreground(boards[0]) as (registry, entry):
        (registry.path).unlink()                                    # entry and projects gone
        assert registries.live_server(registry) is None
        registry.register(boards[0])                                # any request reads the registry
        assert _call(entry["port"], "GET", "/api/server")[0] == 200
        assert registry.server() == entry and registries.live_server(registry) == entry
        assert registries.stop_server(registry) == entry
    assert registry.server() is None


def test_restored_entry_does_not_replace_another_servers_entry(boards):
    with _foreground(boards[0]) as (registry, entry):
        other = {**entry, "pid": entry["pid"] + 1, "token": "other"}
        registry.set_server(other)
        _call(entry["port"], "GET", "/api/server")
        assert registry.server() == other
        registry.set_server(entry)


def test_unknown_registry_keys_survive_a_running_server(boards, state_dir):
    with _foreground(boards[0]) as (registry, entry):
        data = json.loads(registry.path.read_text())
        data["version"] = 9
        data["projects"][0]["title"] = "kept"
        registry.path.write_text(json.dumps(data))
        assert registries.live_server(registry) == entry
        assert main(["--dir", str(boards[1]), "serve"]) == 0
        data = json.loads(registry.path.read_text())
        assert data["version"] == 9 and data["projects"][0]["title"] == "kept"
        assert [p["name"] for p in data["projects"]] == ["alpha", "beta"]


def test_host_alone_gives_no_note(boards, capsys):
    with _foreground(boards[0]) as (_, entry):
        capsys.readouterr()
        assert main(["--dir", str(boards[0]), "serve", "--host", "localhost"]) == 0
        assert capsys.readouterr().out == f"Server running: http://127.0.0.1:{entry['port']}/p/alpha/\n"
        assert main(["--dir", str(boards[0]), "serve", "--port", str(entry["port"])]) == 0
        assert "Note" not in capsys.readouterr().out


def test_version_mismatch_is_noted_and_status_shows_the_version(boards, capsys, monkeypatch):
    from tackdown import cli

    with _foreground(boards[0]) as (_, entry):
        capsys.readouterr()
        assert main(["serve", "--status"]) == 0
        assert f"(pid {os.getpid()}, tackdown {tackdown.__version__})" in capsys.readouterr().out
        assert main(["--json", "serve", "--status"]) == 0
        assert json.loads(capsys.readouterr().out)["version"] == tackdown.__version__
        monkeypatch.setattr(cli, "__version__", "9.9.9")
        assert main(["--dir", str(boards[0]), "serve"]) == 0
        out = capsys.readouterr().out
        assert (f"Note: the running server is tackdown {tackdown.__version__} and this is 9.9.9; "
                "run tackdown serve --stop, then serve again, to use this version.") in out
        assert main(["--dir", str(boards[0]), "--json", "serve"]) == 0
        captured = capsys.readouterr()
        assert json.loads(captured.out)["started"] is False and "is tackdown" in captured.err


# -- fix round 2: finding a server whose entry was lost ---------------------------------

def test_status_and_stop_find_a_detached_server_after_registry_json_is_deleted(boards, capsys, spawned,
                                                                                state_dir):
    assert main(["--dir", str(boards[0]), "serve", "--detach", "--port", "0"]) == 0
    port = Registry().server()["port"]
    capsys.readouterr()
    (state_dir / "registry.json").unlink()
    assert main(["serve", "--status"]) == 0                      # default address: not this server
    assert capsys.readouterr().out.startswith("No server is running.")
    assert main(["serve", "--status", "--port", str(port)]) == 0
    assert capsys.readouterr().out.startswith(f"Server: http://127.0.0.1:{port}/ (pid {spawned[0].pid}")
    assert Registry().server()["pid"] == spawned[0].pid          # the server recorded itself again
    (state_dir / "registry.json").unlink()
    assert main(["serve", "--stop", "--port", str(port)]) == 0
    assert capsys.readouterr().out == f"Stopped the server at http://127.0.0.1:{port}/\n"
    spawned[0].wait(5)
    assert Registry().server() is None


def test_serve_finds_a_server_whose_entry_was_lost_instead_of_starting_one(boards, capsys):
    with _foreground(boards[0]) as (registry, entry):
        registry.path.unlink()
        capsys.readouterr()
        assert main(["--dir", str(boards[1]), "serve", "--port", str(entry["port"])]) == 0
        assert capsys.readouterr().out == f"Server running: http://127.0.0.1:{entry['port']}/p/beta/\n"
        assert registry.server() == entry


def test_start_detached_finds_the_server_holding_the_port(boards, spawned):
    with _foreground(boards[0]) as (registry, entry):
        registry.path.unlink()
        begun = time.monotonic()
        assert registries.start_detached(Registry(), "127.0.0.1", entry["port"]) == entry
        assert time.monotonic() - begun < registries.START_TIMEOUT - 1
        spawned[0].wait(5)
        assert spawned[0].returncode not in (None, 0)            # the child failed to bind and exited


def test_mcp_serve_finds_a_server_whose_entry_was_lost(boards, capsys, monkeypatch, spawned):
    from tackdown import mcp_server

    monkeypatch.setattr(mcp_server, "serve", lambda *a, **k: None)
    with _foreground(boards[0]) as (registry, entry):
        registry.path.unlink()
        monkeypatch.setattr(registries, "DEFAULT_PORT", entry["port"])
        assert main(["--dir", str(boards[1]), "--as", "alpha", "mcp", "--serve"]) == 0
        assert capsys.readouterr().err == "" and spawned == [] and registry.server() == entry


@pytest.fixture
def foreign():
    """A program that is not tackdown answering JSON on a port."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            raw = b'{"pid": 1, "projects": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_a_foreign_program_on_the_port_is_no_server(foreign, capsys):
    assert registries.probe("127.0.0.1", foreign) is None
    assert registries.find_server(Registry(), "127.0.0.1", foreign) is None
    assert main(["serve", "--status", "--port", str(foreign)]) == 0
    assert capsys.readouterr().out.startswith("No server is running.")
    assert main(["serve", "--stop", "--port", str(foreign)]) == 0
    assert capsys.readouterr().out == "No server is running.\n"


def test_a_request_does_not_wait_long_for_a_held_registry_lock(boards, state_dir, capsys):
    with _foreground(boards[0]) as (registry, entry):
        registry.path.unlink()
        lock = state_dir / ".lock"
        lock.write_text("held by a test")
        try:
            begun = time.monotonic()
            assert _call(entry["port"], "GET", "/api/server")[0] == 200
            assert time.monotonic() - begun < 2
            assert "cannot restore the server entry" in capsys.readouterr().err
        finally:
            lock.unlink()
        _call(entry["port"], "GET", "/api/server")                  # lock free: restored now
        assert registry.server() == entry


def test_an_exiting_server_does_not_restore_its_entry(boards):
    registry = Registry()
    provider = RegistryProjects(registry)
    provider.entry = {"pid": 1, "host": "127.0.0.1", "port": 1, "token": "t", "started": "x"}
    registry.register(boards[0])
    seen = []
    real = registry.restore_server

    def exit_meanwhile(entry, current, lock_timeout):
        provider.entry = None                      # shutdown runs between the read and the write
        seen.append(current())
        real(entry, current, lock_timeout)

    registry.restore_server = exit_meanwhile
    assert [p.name for p in provider.projects()] == ["alpha"]
    assert seen == [False] and registry.server() is None


# -- fix round 3 -------------------------------------------------------------------------

def test_defaults_are_read_at_call_time(default_port, no_requests_to_fixed_ports):
    registry = Registry()
    assert registries.find_server(registry) is None
    assert registries.stop_server(registry) is None
    assert no_requests_to_fixed_ports == [default_port, default_port]
    server = make_server(servers.SoloProjects(Path("x")))
    try:
        assert server.server_address == ("127.0.0.1", default_port)
    finally:
        server.server_close()


def test_the_guard_refuses_a_request_to_the_real_default_port():
    with pytest.raises(AssertionError, match="fixed port 8737"):
        registries.probe("127.0.0.1", 8737)


@pytest.fixture
def trickler():
    """A program that sends a byte at a time and never finishes its answer."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    stop = threading.Event()

    def serve():
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except OSError:
                continue
            with conn:
                for byte in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 10_000:
                    if stop.is_set():
                        break
                    try:
                        conn.sendall(bytes([byte]))
                    except OSError:
                        break
                    time.sleep(0.2)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield listener.getsockname()[1]
    stop.set()
    thread.join(5)
    listener.close()


def test_probe_has_an_overall_deadline(trickler):
    begun = time.monotonic()
    assert registries.probe("127.0.0.1", trickler) is None
    assert time.monotonic() - begun < registries._REQUEST_DEADLINE + 1


def test_answer_size_is_capped(monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Big(BaseHTTPRequestHandler):
        def do_GET(self):
            raw = json.dumps({"tackdown": "x", "pad": "a" * 200_000}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            with contextlib.suppress(OSError):
                self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Big)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert registries.probe("127.0.0.1", server.server_address[1]) is None   # truncated: not JSON
    finally:
        server.shutdown()
        server.server_close()
