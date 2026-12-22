# tests/e2e/test_full_game.py
"""A whole game as the app plays it: device login, matchmaking, rounds until game over."""
import httpx

from app.crud import crud_game_content, crud_user
from app.schemas.game_log import Game
from tests.e2e.helpers import Player


def _register(address, name):
    response = httpx.post(f"http://{address}/api/v1/auth/device-login", timeout=10,
                          json={"client_provided_id": f"test-{name}", "client_generated_password": "password123"})
    response.raise_for_status()
    return Player(address, response.json()["user"]["id"])


def test_two_new_devices_play_a_game_to_the_end(server, server_db):
    with server_db() as db:
        crud_game_content.create_sentence_prompt(db, "It is warm.", "warm", "More extreme")
    alice, bob = _register(server, "alice"), _register(server, "bob")
    try:
        alice.find_match()
        game_id = bob.find_match()["game_id"]
        alice.join(game_id)
        alice.expect("info_message_to_player")
        bob.join(game_id)
        for player in (alice, bob):
            player.expect("game_setup_ready")

        for round_number in (1, 2):  # best of three: bob wins the first two
            for player in (alice, bob):
                player.send("client_ready")
            for player in (alice, bob):
                player.expect("round_started")
            if round_number == 2:  # bob starts even rounds
                bob.send("submit_word", word="hot")
                bob.expect("validation_result")
                alice.expect("opponent_turn_ended")
            for mistake in (1, 2, 3):
                alice.send("submit_word", word="wrong")
                alice.expect("validation_result")
                bob.expect("opponent_mistake")
            end = "new_round_started" if round_number == 1 else "game_over"
            results = [player.expect(end) for player in (alice, bob)]

        assert results[0]["game_winner_id"] == str(bob.id)
        assert (results[0]["player1_final_score"], results[0]["player2_final_score"]) == (0, 2)
        with server_db() as db:
            assert db.query(Game).one().status == "finished"
            assert crud_user.get_user(db, bob.id).words_count == 1
            assert crud_user.get_user(db, bob.id).experience > crud_user.get_user(db, alice.id).experience
    finally:
        alice.leave()
        bob.leave()
