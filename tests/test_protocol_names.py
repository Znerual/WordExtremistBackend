"""
Pins the names of the websocket messages and their fields. The Android app reads exactly these
(ServerProtocolTest there); renaming one breaks installed versions without any error.
"""
from typing import get_args

import pytest

from app.models.game import GameStatePlayer
from app.models.validation import WordValidationResult
from app.services import game_service
from tests.services.test_game_service import create_test_game_state

PLAYERS = {"player1_server_id", "player2_server_id"}
SENTENCE = {"current_sentence", "prompt", "word_to_replace"}
TURN = {"current_player_id", "last_action_timestamp", "turn_duration_seconds"}
STATES = PLAYERS | {"player1_state", "player2_state"}
SNAPSHOT = STATES | SENTENCE | TURN | {"game_id", "game_language", "round", "game_active", "max_rounds", "game_status"}

# event type -> every field any variant of it carries
EVENTS = {
    "game_setup_ready": SNAPSHOT,
    "game_state_reconnect": SNAPSHOT,
    "round_started": TURN | {"game_id", "round"},
    "new_round_started": STATES | SENTENCE | TURN | {
        "round_winner_id", "previous_round_end_reason", "new_round_number", "game_active", "game_status"},
    "validation_result": {"word", "is_valid", "message", "creativity_score"},
    "judge_unavailable": {"word", "message"},  # plus turn_time_left_seconds, added by the socket
    "opponent_mistake": {"player_id", "mistakes"},
    "opponent_turn_ended": {"opponent_player_id", "opponent_played_word", "creativity_score", "current_player_id",
                            "game_id", "current_sentence", "game_active", "last_action_timestamp"},
    "timeout": TURN | {"player_id", "game_id", "game_active", "mistakes", "mistake_charged"},
    "game_over": PLAYERS | {"game_winner_id", "player1_final_score", "player2_final_score", "reason"},
    "player_disconnected_inform": {"player_id", "message", "game_winner_id"},
    "emoji_broadcast": {"emoji", "sender_id"},
    "info_message_to_player": {"message"},
    "error_message_to_player": {"message"},
    "error_message_broadcast": {"message"},
}


def test_event_types():
    assert set(get_args(game_service.GameEventType)) == set(EVENTS)


def test_player_state_fields():
    assert set(GameStatePlayer.model_fields) == {
        "id", "name", "level", "score", "mistakes_in_current_round", "words_played", "is_bot"}


@pytest.fixture
def seen(db_session, mocker):
    """Plays through every situation that the game service reports."""
    prompt = create_test_game_state().sentence_prompt
    mocker.patch("app.crud.crud_game_content.get_random_sentence_prompt", return_value=prompt)

    def judge(**kwargs):
        return WordValidationResult(is_valid=kwargs["word"] != "wrong", judged=kwargs["word"] != "xerox",
                                    creativity_score=1), 1

    mocker.patch("app.services.game_service.validate_word_against_prompt", side_effect=judge)
    events = []

    def act(state, player, action, **payload):
        events.extend(game_service.process_player_game_action(state, player, action, payload, db_session)[1])

    state = create_test_game_state()
    state.status = "waiting_for_ready"
    events.extend(game_service.initialize_new_game_state("test_game_1", state, db_session)[1])
    events.append(game_service.prepare_reconnect_state_payload("test_game_1", state, 1))
    act(state, 1, "client_ready")
    act(state, 2, "client_ready")
    act(state, 2, "submit_word", word="early")
    act(state, 1, "nonsense")
    act(state, 1, "send_emoji", emoji="HEART")
    act(state, 1, "submit_word", word="")
    act(state, 1, "submit_word", word="xerox")
    act(state, 1, "submit_word", word="wrong")
    act(state, 1, "submit_word", word="hot")
    act(state, 2, "submit_word", word="hot")
    act(state, 2, "timeout")
    act(state, 1, "timeout")  # double timeout: next round
    state.status = "in_progress"
    events.extend(game_service.handle_player_disconnect(state, 1, db_session)[1])
    mocker.patch("app.crud.crud_game_content.get_random_sentence_prompt", return_value=None)
    events.extend(game_service.initialize_new_game_state("test_game_2", create_test_game_state(), db_session)[1])
    return events


def test_event_fields(seen):
    fields = {}
    for event in seen:
        fields.setdefault(event.type, set()).update(event.payload)
    # The socket handler itself sends this one, while a player waits for the opponent.
    fields["info_message_to_player"] = {"message"}
    assert fields == EVENTS


@pytest.mark.parametrize("action, payload", [
    ("client_ready", {}), ("submit_word", {"word": "hot"}), ("send_emoji", {"emoji": "HEART"}),
])
def test_actions_the_app_sends_are_known(db_session, mocker, action, payload):
    mocker.patch("app.services.game_service.validate_word_against_prompt",
                 return_value=(WordValidationResult(is_valid=True, creativity_score=1), 1))
    state = create_test_game_state()
    events = game_service.process_player_game_action(state, 1, action, payload, db_session)[1]
    assert "error_message_to_player" not in [event.type for event in events]
