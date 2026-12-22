# tests/e2e/test_game_cleanup.py
import time

from app.api import matchmaking, websockets as game_sockets
from app.services import matchmaking_service


def _wait_for(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.02)


def test_game_is_removed_when_the_last_player_leaves(started):
    alice, bob, game_id = started
    alice.leave()
    bob.expect("player_disconnected_inform")
    assert game_id in matchmaking_service.active_games  # bob is still looking at the result
    bob.leave()

    _wait_for(lambda: game_id not in matchmaking_service.active_games)
    assert game_id not in game_sockets.game_locks
    assert game_id not in game_sockets.active_turn_timers
    assert not matchmaking.player_match_status


def test_finished_game_is_not_offered_again(started):
    alice, bob, game_id = started
    alice.leave()
    bob.expect("player_disconnected_inform")
    # Bob has not closed his socket yet, but alice wants to play again.
    assert alice.find_match() ["status"] == "waiting"


def test_abandoned_matches_are_swept(matched):
    _, _, game_id = matched
    game_sockets.discard_idle_games()
    assert game_id in matchmaking_service.active_games  # just matched, players may still connect

    matchmaking_service.get_full_game_state(game_id).last_action_timestamp -= 3600
    game_sockets.discard_idle_games()
    assert game_id not in matchmaking_service.active_games
    assert not matchmaking.player_match_status
