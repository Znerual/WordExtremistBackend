# tests/api/test_admin_pages.py
import pytest

from app.api import deps
from app.core import security
from app.crud import crud_user


@pytest.fixture
def admin_client(client, db_session):
    admin = crud_user.create_user_admin(db_session, user_data={
        "username": "admin", "email": "admin@example.com", "is_superuser": True,
        "play_games_player_id": "admin-pgs",
    })
    db_session.commit()
    client.cookies.set(deps.ACCESS_TOKEN_COOKIE_NAME, security.create_access_token({"sub": str(admin.id)}))
    yield client
    client.cookies.clear()
    db_session.delete(admin)
    db_session.commit()


@pytest.mark.parametrize("path", [
    "/admin/login", "/admin/", "/admin/logs", "/admin/logs?group_by=game_id", "/admin/users",
    "/admin/user/add", "/admin/sentence-prompts", "/admin/game-logs", "/admin/monitoring",
])
def test_admin_page_renders(admin_client, path):
    response = admin_client.get(path, headers={"accept": "text/html"})
    assert response.status_code == 200
    assert "<html" in response.text
