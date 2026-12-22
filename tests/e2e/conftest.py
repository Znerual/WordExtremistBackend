# tests/e2e/conftest.py
"""Runs the application on a real uvicorn server, with its own SQLite file."""
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from websockets.sync.client import connect

from app.api import deps, websockets as game_sockets
from app.core import security
from app.core.config import settings
from app.crud import crud_game_content, crud_user
from app.db.base import Base
from app.main import app
from app.models.validation import WordValidationResult
from app.services import game_service


@pytest.fixture
def server_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/e2e.db", connect_args={"check_same_thread": False, "timeout": 10})
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    previous_override = app.dependency_overrides[deps.get_db]
    app.dependency_overrides[deps.get_db] = get_db
    # Timers and bot turns open their own sessions.
    monkeypatch.setattr(game_sockets, "SessionLocal", session_factory)
    yield session_factory
    app.dependency_overrides[deps.get_db] = previous_override
    engine.dispose()


@pytest.fixture
def words_are_valid(monkeypatch):
    """Stands in for the Gemini judge."""
    def judge(**kwargs):
        return WordValidationResult(is_valid=kwargs["word"] != "wrong", creativity_score=3, from_cache=False), 1

    monkeypatch.setattr(game_service, "validate_word_against_prompt", judge)


@pytest.fixture
def server(server_db, words_are_valid):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    uvicorn_server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_config=None))
    thread = threading.Thread(target=uvicorn_server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not uvicorn_server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.01)
    yield f"127.0.0.1:{port}"
    for task in list(game_sockets.active_turn_timers.values()):
        task.get_loop().call_soon_threadsafe(task.cancel)
    uvicorn_server.should_exit = True
    thread.join(timeout=10)
    game_sockets.active_turn_timers.clear()


class Player:
    def __init__(self, address, user_id):
        self.address, self.id = address, user_id
        self.token = security.create_access_token({"sub": str(user_id)})
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.socket = None

    def find_match(self):
        response = httpx.get(f"http://{self.address}/api/v1/matchmaking/find", headers=self.headers, timeout=10)
        response.raise_for_status()
        return response.json()

    def join(self, game_id):
        # The query parameter is what installed app versions send.
        self.socket = connect(f"ws://{self.address}/ws/game/{game_id}?token={self.token}", open_timeout=10)

    def send(self, action_type, **payload):
        self.socket.send(json.dumps({"action_type": action_type, "payload": payload}))

    def expect(self, event_type, timeout=5):
        message = json.loads(self.socket.recv(timeout=timeout))
        assert message["type"] == event_type, message
        return message.get("payload")

    def expect_silence(self, seconds=0.3):
        with pytest.raises(TimeoutError):
            message = self.socket.recv(timeout=seconds)
            raise AssertionError(message)

    def leave(self):
        if self.socket:
            self.socket.close()


@pytest.fixture
def players(server, server_db):
    with server_db() as db:
        crud_game_content.create_sentence_prompt(db, "It is warm.", "warm", "More extreme")
        ids = [crud_user.create_user_admin(db, {"username": name, "play_games_player_id": f"{name}-pgs"}).id
               for name in ("alice", "bob")]
    pair = [Player(server, user_id) for user_id in ids]
    yield pair
    for player in pair:
        player.leave()


@pytest.fixture
def matched(players):
    """Two players who have been matched with each other; returns them and the game ID."""
    alice, bob = players
    assert alice.find_match()["status"] == "waiting"
    game_id = bob.find_match()["game_id"]
    assert alice.find_match()["game_id"] == game_id
    return alice, bob, game_id


@pytest.fixture
def started(matched):
    """A human game in which round 1 has started and it is alice's turn."""
    alice, bob, game_id = matched
    alice.join(game_id)
    alice.expect("info_message_to_player")
    bob.join(game_id)
    for player in (alice, bob):
        player.expect("game_setup_ready")
    alice.send("client_ready")
    bob.send("client_ready")
    for player in (alice, bob):
        assert player.expect("round_started")["current_player_id"] == str(alice.id)
    return alice, bob, game_id
