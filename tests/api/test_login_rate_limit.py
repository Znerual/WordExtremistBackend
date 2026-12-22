"""Password guessing and mass registration are slowed down; normal use is not."""
import pytest

from app.core import rate_limit
from app.core.config import settings
from app.core.security import get_password_hash
from app.crud import crud_user

DEVICE_LOGIN = "/api/v1/auth/device-login"


@pytest.fixture(autouse=True)
def small_limits(monkeypatch):
    monkeypatch.setattr(settings, "DEVICE_LOGIN_LIMIT", 3)
    monkeypatch.setattr(settings, "ADMIN_LOGIN_LIMIT", 2)
    monkeypatch.setattr(settings, "LOGIN_LIMIT_WINDOW_SECONDS", 60)


def _login(client, device, password="password123", **headers):
    return client.post(DEVICE_LOGIN, headers=headers,
                       json={"client_provided_id": device, "client_generated_password": password})


def test_repeated_logins_of_a_registered_device_are_not_limited(client):
    for _ in range(10):
        assert _login(client, "my-device").status_code == 200


def test_wrong_passwords_are_limited(client):
    assert _login(client, "victim").status_code == 200  # the registration counts as one
    for _ in range(2):
        assert _login(client, "victim", "guess-guess").status_code == 401
    blocked = _login(client, "victim", "guess-guess")
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["Retry-After"]) <= 60
    # Not even the right password gets through, or guessing would pay off.
    assert _login(client, "victim").status_code == 429


def test_registrations_are_limited(client):
    for number in range(3):
        assert _login(client, f"device-{number}").status_code == 200
    assert _login(client, "device-4").status_code == 429


def test_forwarded_header_does_not_change_the_address(client):
    for number in range(3):
        assert _login(client, f"device-{number}", **{"X-Forwarded-For": f"10.0.0.{number}"}).status_code == 200
    assert _login(client, "device-4", **{"X-Forwarded-For": "10.0.0.9"}).status_code == 429


def test_the_limit_ends_after_the_window(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    for number in range(3):
        _login(client, f"device-{number}")
    assert _login(client, "device-4").status_code == 429
    now[0] += 61
    assert _login(client, "device-4").status_code == 200


def test_a_limit_of_zero_switches_it_off(client, monkeypatch):
    monkeypatch.setattr(settings, "DEVICE_LOGIN_LIMIT", 0)
    for number in range(8):
        assert _login(client, f"device-{number}").status_code == 200


def test_admin_login_is_limited(client, db_session):
    crud_user.create_user_admin(db_session, {
        "email": "admin@example.com", "username": "admin", "is_superuser": True,
        "hashed_password": get_password_hash("right-password"), "play_games_player_id": "admin"})

    def login(password):
        return client.post("/admin/login", data={"username": "admin@example.com", "password": password},
                           follow_redirects=False)

    for _ in range(5):  # successful logins do not count
        assert "set-cookie" in login("right-password").headers
    client.cookies.clear()
    for _ in range(2):
        assert login("wrong").status_code == 303
    blocked = login("right-password")
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers
    assert "set-cookie" not in blocked.headers
    assert "Too many" in blocked.text
    # The two logins are counted separately.
    assert _login(client, "my-device").status_code == 200


def test_memory_stays_bounded(monkeypatch):
    monkeypatch.setattr(rate_limit, "MAX_TRACKED_ADDRESSES", 5)
    for number in range(20):
        rate_limit.record("device", f"address-{number}")
    assert len(rate_limit._attempts) <= 5
