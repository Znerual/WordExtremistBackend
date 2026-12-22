# tests/services/test_word_validator.py
from unittest.mock import MagicMock

import pytest

from app.core.config import settings
from app.crud import crud_game_log
from app.schemas.game_log import WordSubmission
from app.services import game_service, word_validator
from tests.services.test_game_service import create_test_game_state


@pytest.fixture
def gemini(monkeypatch):
    """A fake Gemini client; set `.generate_content` to script its answers."""
    model = MagicMock()
    model.generate_content.return_value.text = '{"is_valid": false, "creativity_score": 0, "reason": "no"}'
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(word_validator.genai, "configure", lambda **kwargs: None)
    monkeypatch.setattr(word_validator.genai, "GenerativeModel", lambda name: model)
    return model


def _validate(db, word):
    return word_validator.validate_word_against_prompt(
        db=db, word=word, sentence_prompt_id=1, target_word="tired", prompt_text="MORE",
        sentence_text="I am tired.")[0]


@pytest.mark.parametrize("pattern", ["%", "exhaust_d", "ex%"])
def test_wildcards_do_not_match_cached_words(db_session, gemini, pattern):
    crud_game_log.log_word_submission(db_session, game_db_id=1, round_number=1, user_id=1, sentence_prompt_id=1,
                                      submitted_word="exhausted", time_taken_ms=1, is_valid=True, creativity_score=5)
    result = _validate(db_session, pattern)
    assert not result.from_cache and not result.is_valid


def test_cache_still_ignores_case(db_session, gemini):
    crud_game_log.log_word_submission(db_session, game_db_id=1, round_number=1, user_id=1, sentence_prompt_id=1,
                                      submitted_word="Exhausted", time_taken_ms=1, is_valid=True, creativity_score=5)
    assert _validate(db_session, "exhausted").from_cache


@pytest.mark.parametrize("failure", [
    RuntimeError("503 service unavailable"),
    word_validator.google_exceptions.ResourceExhausted("quota"),
    "not json",
])
def test_failed_checks_are_not_cached_as_invalid(db_session, gemini, failure):
    if isinstance(failure, str):
        gemini.generate_content.return_value.text = failure
    else:
        gemini.generate_content.side_effect = failure
    state = create_test_game_state()

    game_service.process_player_game_action(state, 1, "submit_word", {"word": "exhausted"}, db_session)

    assert db_session.query(WordSubmission).count() == 0


def test_real_rejections_are_still_cached(db_session, gemini):
    state = create_test_game_state()
    game_service.process_player_game_action(state, 1, "submit_word", {"word": "rested"}, db_session)
    assert db_session.query(WordSubmission).one().is_valid is False


def test_gemini_calls_have_a_time_limit(db_session, gemini):
    _validate(db_session, "rested")
    assert gemini.generate_content.call_args.kwargs["request_options"]["timeout"] == settings.GEMINI_TIMEOUT_SECONDS


def test_a_repeated_word_is_not_cached_as_invalid(db_session, gemini):
    gemini.generate_content.return_value.text = '{"is_valid": true, "creativity_score": 4, "reason": "ok"}'
    state = create_test_game_state()
    game_service.process_player_game_action(state, 1, "submit_word", {"word": "exhausted"}, db_session)
    _, events = game_service.process_player_game_action(state, 2, "submit_word", {"word": "exhausted"}, db_session)

    assert [(e.type, e.target_player_id) for e in events] == [("validation_result", 2), ("opponent_mistake", 1)]
    assert db_session.query(WordSubmission).count() == 2  # still in the log
    assert _validate(db_session, "exhausted").is_valid


def test_real_rejections_stay_cached(db_session, gemini):
    game_service.process_player_game_action(
        create_test_game_state(), 1, "submit_word", {"word": "table"}, db_session)
    result = _validate(db_session, "table")
    assert result.from_cache and not result.is_valid
