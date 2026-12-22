"""A word that Gemini could not judge must not cost the player anything."""
import time

import pytest

from app.core.config import settings
from app.crud import crud_user
from app.models.validation import WordValidationResult
from app.schemas.game_log import WordSubmission
from app.services import bot_service, game_service, matchmaking_service

TURN = 2  # seconds


@pytest.fixture(autouse=True)
def broken_judge(server, monkeypatch):
    """Fails for every word starting with "x"; `delay` makes it slow."""
    delay = {"seconds": 0}

    def judge(**kwargs):
        time.sleep(delay["seconds"])
        if kwargs["word"].startswith("x"):
            return WordValidationResult(is_valid=False, judged=False, error_message="503 secret detail"), 1
        return WordValidationResult(is_valid=True, creativity_score=3), 1

    monkeypatch.setattr(settings, "DEFAULT_TURN_DURATION_SECONDS", TURN)
    monkeypatch.setattr(settings, "JUDGE_RETRY_MIN_SECONDS", 1, raising=False)
    monkeypatch.setattr(game_service, "validate_word_against_prompt", judge)
    return delay


def _fail_a_word(player, word="xerox"):
    player.send("submit_word", word=word)
    notice = player.expect("judge_unavailable")
    resumed = player.expect("round_started")  # what re-enables the input of installed apps
    assert resumed["current_player_id"] == str(player.id)
    assert notice["word"] == word and "secret" not in notice["message"]
    return notice


def test_failed_check_costs_nothing_and_can_be_repeated(started, server_db):
    alice, bob, game_id = started
    _fail_a_word(alice)
    state = matchmaking_service.get_full_game_state(game_id)
    assert state.players[alice.id].mistakes_in_current_round == 0
    assert state.current_player_id == alice.id
    assert state.words_played_this_round_all == []
    bob.expect_silence()
    with server_db() as db:
        assert db.query(WordSubmission).count() == 0

    alice.send("submit_word", word="hot")
    assert alice.expect("validation_result")["is_valid"] is True
    bob.expect("opponent_turn_ended")


def test_time_spent_judging_is_given_back(started, broken_judge):
    alice, bob, game_id = started
    broken_judge["seconds"] = TURN * 1.5  # the turn would be over before the answer
    start = time.monotonic()
    alice.send("submit_word", word="xerox")
    notice = alice.expect("judge_unavailable", timeout=TURN * 2)
    alice.expect("round_started")
    assert notice["turn_time_left_seconds"] >= TURN * 0.8
    broken_judge["seconds"] = 0
    alice.send("submit_word", word="hot")
    alice.expect("validation_result")
    bob.expect("opponent_turn_ended")
    assert matchmaking_service.get_full_game_state(game_id).players[alice.id].mistakes_in_current_round == 0
    assert time.monotonic() - start < TURN * 2.5


def test_timeout_after_a_failed_check_is_free(started):
    alice, bob, game_id = started
    _fail_a_word(alice)
    for player in (alice, bob):
        passed = player.expect("timeout", timeout=TURN + 2)
        assert passed["current_player_id"] == str(bob.id)
        assert passed["mistake_charged"] is False and passed["mistakes"] == 0
    state = matchmaking_service.get_full_game_state(game_id)
    assert state.players[alice.id].mistakes_in_current_round == 0
    assert state.consecutive_timeouts == 0
    # Bob's own timeout is charged as usual.
    for player in (alice, bob):
        assert player.expect("timeout", timeout=TURN + 2)["mistake_charged"] is True


def test_time_is_not_given_back_for_ever(started):
    alice, _, _ = started
    for _ in range(3):
        _fail_a_word(alice)
    time.sleep(TURN * 0.6)
    assert _fail_a_word(alice)["turn_time_left_seconds"] < TURN * 0.6


def test_bot_does_not_loop_when_the_judge_is_down(server_db, players, monkeypatch):
    human = players[0]
    moves = []

    def bot_move(game_state, db):
        moves.append(1)
        return "xylophone", 1

    monkeypatch.setattr(bot_service, "get_bot_move", bot_move)
    with server_db() as db:
        game_id, bot = matchmaking_service.create_bot_match(crud_user.get_user(db, human.id), "en", db)
        bot_id = bot.id
    matchmaking_service.get_full_game_state(game_id).matchmaking_player_order = [bot_id, human.id]

    human.join(game_id)
    human.expect("game_setup_ready")
    human.send("client_ready")
    human.expect("round_started")
    assert human.expect("opponent_turn_ended")["opponent_played_word"] == "xylophone"
    assert len(moves) == 1
    assert matchmaking_service.get_full_game_state(game_id).players[bot_id].mistakes_in_current_round == 0
