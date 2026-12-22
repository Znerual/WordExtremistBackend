# tests/api/test_public_profile.py
import datetime

import pytest

from app.core import security
from app.crud import crud_user


@pytest.fixture
def two_users(db_session):
    viewer = crud_user.create_user_admin(db_session, user_data={
        "username": "viewer", "play_games_player_id": "viewer-pgs",
    })
    target = crud_user.create_user_admin(db_session, user_data={
        "username": "target", "play_games_player_id": "target-pgs", "email": "target@example.com",
        "client_provided_id": "target-device-id", "birthday": datetime.date(1990, 1, 2),
        "gender": "other", "country": "AT",
    })
    yield viewer, target
    for user in (viewer, target):
        db_session.delete(user)
    db_session.commit()


def test_other_profile_requires_login(client, two_users):
    _, target = two_users
    response = client.get(f"/api/v1/auth/users/others/{target.id}")
    assert response.status_code == 401
    assert "target@example.com" not in response.text


def test_other_profile_is_reduced(client, two_users):
    viewer, target = two_users
    token = security.create_access_token({"sub": str(viewer.id)})
    response = client.get(f"/api/v1/auth/users/others/{target.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert set(response.json()) == {
        "id", "username", "profile_pic_url", "country", "created_at", "level", "experience", "words_count",
    }
