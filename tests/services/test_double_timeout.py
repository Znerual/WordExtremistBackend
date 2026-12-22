"""Two turns in a row that end in a timeout, with no word played in between, end the round."""
import pytest

from app.services import game_service
from tests.services.test_game_service import create_test_game_state


@pytest.fixture(autouse=True)
def judge(mocker):
    def verdict(**kwargs):
        return game_service.WordValidationResult(is_valid=kwargs["word"] != "wrong", creativity_score=1), 1

    mocker.patch("app.services.game_service.validate_word_against_prompt", side_effect=verdict)


def _act(db, state, player, action, **payload):
    return [e.type for e in game_service.process_player_game_action(state, player, action, payload, db)[1]]


def test_two_timeouts_in_a_row_end_the_round(db_session, mocker):
    end = mocker.patch("app.services.game_service._handle_round_or_game_end",
                       side_effect=lambda state, *args: (state, []))
    state = create_test_game_state()
    _act(db_session, state, 1, "timeout")
    _act(db_session, state, 2, "timeout")
    assert end.call_count == 1


@pytest.mark.parametrize("word", ["exhausted", "wrong", "tired"])  # valid, invalid, repeated
def test_a_submitted_word_between_two_timeouts_restarts_the_count(db_session, word):
    state = create_test_game_state()
    state.words_played_this_round_all = ["tired"]
    _act(db_session, state, 1, "timeout")
    _act(db_session, state, 2, "submit_word", word=word)
    assert state.consecutive_timeouts == 0
    assert _act(db_session, state, state.current_player_id, "timeout") == ["timeout"]
    assert state.current_round == 1 and state.consecutive_timeouts == 1


def test_emojis_and_empty_words_do_not_restart_the_count(db_session):
    state = create_test_game_state()
    _act(db_session, state, 1, "timeout")
    _act(db_session, state, 2, "send_emoji", emoji="HEART")
    _act(db_session, state, 2, "submit_word", word="  ")
    assert state.consecutive_timeouts == 1
