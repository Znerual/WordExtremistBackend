# tests/api/test_route_authentication.py
"""Every route needs a login unless it is listed here on purpose."""
import re

import pytest

from app.api import admin, deps
from app.core import security
from app.crud import crud_user
from app.main import app

PUBLIC_API_ROUTES = {
    ("post", "/api/v1/auth/device-login"),  # this is how a client logs in
    ("post", "/api/v1/auth/google/link-device"),  # verifies the Google ID token in the body
    ("get", "/api/v1/game-content/sentence-prompt/random"),
    ("get", "/api/v1/health"),
}

PROMPT = {"id": 0, "sentence_text": "It is warm.", "target_word": "warm", "prompt_text": "More extreme",
          "difficulty": 1, "language": "en"}


def _concrete(path):
    return re.sub(r"\{[^}]+\}", "1", path)


def test_api_routes_reject_anonymous_requests(client):
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            if (method, path) in PUBLIC_API_ROUTES:
                continue
            response = client.request(method.upper(), _concrete(path), json=PROMPT)
            assert response.status_code == 401, f"{method.upper()} {path} -> {response.status_code}"
            checked += 1
    assert checked >= 8


def test_admin_routes_reject_anonymous_requests(client):
    for route in admin.protected_router.routes:
        for method in route.methods:
            response = client.request(method, "/admin" + _concrete(route.path), follow_redirects=False)
            assert response.status_code == 401, f"{method} {route.path} -> {response.status_code}"


@pytest.mark.parametrize("is_admin, expected", [(False, 401), (True, 201)])
def test_only_admins_create_sentence_prompts(client, db_session, is_admin, expected):
    user = crud_user.create_user_admin(db_session, user_data={
        "username": "u", "play_games_player_id": "u-pgs", "is_superuser": is_admin,
    })
    client.cookies.set(deps.ACCESS_TOKEN_COOKIE_NAME, security.create_access_token({"sub": str(user.id)}))
    try:
        response = client.post("/api/v1/game-content/sentence-prompts/", json=PROMPT)
    finally:
        client.cookies.clear()
    assert response.status_code == expected


@pytest.mark.parametrize("target, expected", [
    ("/admin/users", "/admin/users"),
    ("https://evil.example/", "/admin/"),
    ("//evil.example/", "/admin/"),
    ("/\\evil.example/", "/admin/"),
])
def test_admin_login_only_redirects_to_local_paths(client, db_session, target, expected):
    crud_user.create_user_admin(db_session, user_data={
        "username": "a", "email": "a@example.com", "play_games_player_id": "a-pgs", "is_superuser": True,
        "hashed_password": security.get_password_hash("secret-password"),
    })
    response = client.post("/admin/login", params={"next": target}, follow_redirects=False,
                           data={"username": "a@example.com", "password": "secret-password"})
    client.cookies.clear()
    assert response.headers["location"] == expected
