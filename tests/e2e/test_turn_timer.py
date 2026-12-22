# tests/e2e/test_turn_timer.py
import time

import pytest

from app.api import websockets as game_sockets
from app.core.config import settings
from app.crud import crud_user
from app.services import bot_service, matchmaking_service

TURN = 2  # seconds


@pytest.fixture(autouse=True)
def short_turns(monkeypatch):
    monkeypatch.setattr(settings, "DEFAULT_TURN_DURATION_SECONDS", TURN)


def test_timer_after_a_timeout_belongs_to_the_next_turn(started):
    alice, bob, game_id = started
    for player in (alice, bob):
        assert player.expect("timeout", timeout=TURN + 1)["current_player_id"] == str(bob.id)
    # The server schedules the timer just after it has sent the event.
    deadline = time.monotonic() + TURN / 4
    while game_id not in game_sockets.active_turn_timers:
        assert time.monotonic() < deadline, "the timer for bob's turn was forgotten"
        time.sleep(0.01)

    time.sleep(TURN * 0.6)
    bob.send("submit_word", word="hot")
    bob.expect("validation_result")
    alice.expect("opponent_turn_ended")
    # Bob's timer must not fire during alice's turn.
    alice.expect_silence(TURN * 0.7)
    assert matchmaking_service.get_full_game_state(game_id).current_player_id == alice.id


@pytest.mark.parametrize("sender, action, payload", [
    ("bob", "send_emoji", {"emoji": "THUMBS_UP"}),  # out of turn
    ("alice", "send_emoji", {"emoji": "THUMBS_UP"}),
    ("alice", "submit_word", {"word": "wrong"}),  # a mistake does not buy more time
    ("alice", "nonsense", {}),
])
def test_other_messages_do_not_restart_the_turn_timer(started, sender, action, payload):
    alice, bob, _ = started
    start = time.monotonic()
    time.sleep(TURN * 0.7)
    {"alice": alice, "bob": bob}[sender].send(action, **payload)

    while True:
        message = alice.socket.recv(timeout=TURN)
        if '"type":"timeout"' in message.replace(" ", ""):
            break
    assert time.monotonic() - start < TURN * 1.35


def test_bot_moves_once_and_the_human_gets_a_timer(server_db, players, monkeypatch):
    human = players[0]
    moves = []

    def bot_move(game_state, db):
        moves.append(game_state.current_player_id)
        return "hot", 1

    monkeypatch.setattr(bot_service, "get_bot_move", bot_move)
    with server_db() as db:
        game_id, bot = matchmaking_service.create_bot_match(crud_user.get_user(db, human.id), "en", db)
        bot_id = bot.id
    matchmaking_service.get_full_game_state(game_id).matchmaking_player_order = [bot_id, human.id]

    human.join(game_id)
    human.expect("game_setup_ready")
    human.send("client_ready")
    human.expect("round_started")
    for _ in range(3):  # during the bot's turn
        human.send("send_emoji", emoji="THUMBS_UP")

    assert human.expect("opponent_turn_ended")["opponent_played_word"] == "hot"
    assert human.expect("timeout", timeout=TURN + 1)["player_id"] == str(human.id)
    assert moves[0] == bot_id
    assert len([m for m in moves if m == bot_id]) <= 2  # one per bot turn, not one per message


def test_a_client_cannot_declare_its_own_timeout(started):
    alice, bob, game_id = started
    alice.send("timeout")
    alice.send("send_emoji", emoji="THUMBS_UP")
    bob.expect("emoji_broadcast", timeout=1)  # the server has handled both messages
    state = matchmaking_service.get_full_game_state(game_id)
    assert state.current_player_id == alice.id
    assert state.players[alice.id].mistakes_in_current_round == 0
