from datetime import datetime, timedelta

import pytest

from tackdown.store import init_board


@pytest.fixture
def store(tmp_path):
    return init_board(tmp_path / "tackdown", name="Test", prefix="TD",
                      agents=["claude", "alpha", "beta"], default_agent="claude")


from tackdown.board import Board
from tackdown.model import Card


@pytest.fixture
def board(store):
    ticks = iter(range(10**6))
    start = datetime(2026, 12, 6, 12, 0, 0)

    def ticking_clock():
        return (start + timedelta(seconds=next(ticks))).strftime("%Y-%m-%dT%H:%M:%SZ")

    return Board(store.root, clock=ticking_clock)


def board_problems(board):
    """`board.check()` without the warning for an agent that has nothing on the board (design 20.2)."""
    return [p for p in board.check() if not p.message.endswith("has no assigned card, has written no note and has no inbox items")]


def make_card(store, id, **fields):
    fields.setdefault("title", id)
    fields.setdefault("type", "task")
    fields.setdefault("state", "todo")
    card = Card(id=id, **fields)
    store.write_card(card)
    return card


@pytest.fixture
def cli_dir(tmp_path):
    init_board(tmp_path / "tackdown", name="Demo", prefix="DM",
               agents=["claude", "alpha"], default_agent="claude")
    return str(tmp_path / "tackdown")


@pytest.fixture(autouse=True)
def state_dir(tmp_path_factory, monkeypatch):
    """Every test gets its own per-user state directory; the real one is never touched."""
    path = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("TACKDOWN_STATE_DIR", str(path))
    return path


@pytest.fixture(autouse=True)
def default_port(monkeypatch):
    """The default page server port is a closed ephemeral port, so a probe of the default address
    never reaches a real server."""
    import socket

    from tackdown import registry

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(registry, "DEFAULT_PORT", port)
    return port


FORBIDDEN_PORTS = {8737, 8765, 8766, 8770}


@pytest.fixture(autouse=True)
def no_requests_to_fixed_ports(monkeypatch, default_port):
    """Fail any test whose code sends a request to the real default port or another fixed port."""
    from tackdown import registry

    real = registry._request
    sent = []

    def guarded(entry, *args, **kwargs):
        assert entry["port"] not in FORBIDDEN_PORTS, f"request to fixed port {entry['port']}"
        sent.append(entry["port"])
        return real(entry, *args, **kwargs)

    monkeypatch.setattr(registry, "_request", guarded)
    return sent
