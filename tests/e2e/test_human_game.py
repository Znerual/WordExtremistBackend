# tests/e2e/test_human_game.py
import logging

from app.services import matchmaking_service


def _play_turn(acting, waiting, word):
    acting.send("submit_word", word=word)
    assert acting.expect("validation_result")["is_valid"] is True
    turn = waiting.expect("opponent_turn_ended")
    assert turn["opponent_played_word"] == word
    assert turn["current_player_id"] == str(waiting.id)


def test_two_players_connect_start_and_play(started, caplog):
    alice, bob, game_id = started

    _play_turn(alice, bob, "hot")
    _play_turn(bob, alice, "boiling")
    _play_turn(alice, bob, "scorching")

    state = matchmaking_service.get_full_game_state(game_id)
    assert state.status == "in_progress"
    assert state.words_played_this_round_all == ["hot", "boiling", "scorching"]

    alice.leave()
    assert bob.expect("player_disconnected_inform")["game_winner_id"] == str(bob.id)
    assert bob.expect("game_over")["reason"] == "opponent_disconnected"


def test_tokens_do_not_reach_the_server_logs(matched, caplog):
    alice, _, game_id = matched
    caplog.set_level(logging.DEBUG)
    alice.join(game_id)
    alice.expect("info_message_to_player")
    assert "token=[redacted]" in caplog.text
    assert alice.token not in caplog.text


def test_player_can_drop_and_rejoin_before_the_opponent_arrives(matched):
    alice, bob, game_id = matched
    alice.join(game_id)
    alice.expect("info_message_to_player")
    alice.leave()
    alice.join(game_id)
    alice.expect("info_message_to_player")
    bob.join(game_id)
    alice.expect("game_setup_ready")
    bob.expect("game_setup_ready")


def test_replacing_a_connection_does_not_forfeit_the_game(started):
    alice, bob, game_id = started
    stale = alice.socket
    alice.join(game_id)
    alice.expect("game_state_reconnect")
    stale.close()
    bob.expect_silence()
    assert matchmaking_service.get_full_game_state(game_id).status == "in_progress"
    _play_turn(alice, bob, "hot")


def test_three_wrong_words_end_the_round(started):
    alice, bob, _ = started
    for mistake in (1, 2, 3):
        alice.send("submit_word", word="wrong")
        assert alice.expect("validation_result")["is_valid"] is False
        assert bob.expect("opponent_mistake")["mistakes"] == mistake
    for player in (alice, bob):
        new_round = player.expect("new_round_started")
        assert new_round["previous_round_end_reason"] == "invalid_word_max_mistakes"
        assert new_round["round_winner_id"] == str(bob.id)
