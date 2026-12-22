# tests/e2e/test_slow_judge.py
"""The Gemini call is synchronous and slow; it must not stall the server."""
import time

import httpx
import pytest

from app.core.config import settings
from app.models.validation import WordValidationResult
from app.services import game_service

JUDGING_TIME = 1.5  # seconds


@pytest.fixture(autouse=True)
def slow_judge(server, monkeypatch):
    def judge(**kwargs):
        time.sleep(JUDGING_TIME)
        return WordValidationResult(is_valid=True, creativity_score=3), 1

    monkeypatch.setattr(settings, "DEFAULT_TURN_DURATION_SECONDS", 1)
    monkeypatch.setattr(game_service, "validate_word_against_prompt", judge)


def test_server_answers_while_a_word_is_judged(started, server):
    alice, bob, _ = started
    alice.send("submit_word", word="hot")
    time.sleep(0.2)
    start = time.monotonic()
    httpx.get(f"http://{server}/api/v1/health", timeout=5).raise_for_status()
    assert time.monotonic() - start < JUDGING_TIME / 3


def test_a_word_sent_in_time_is_not_timed_out_while_being_judged(started):
    alice, bob, _ = started
    bob.send("send_emoji", emoji="THUMBS_UP")
    alice.expect("emoji_broadcast")
    alice.send("submit_word", word="hot")
    alice.expect("validation_result", timeout=JUDGING_TIME + 1)
    assert bob.expect("opponent_turn_ended")["opponent_played_word"] == "hot"
