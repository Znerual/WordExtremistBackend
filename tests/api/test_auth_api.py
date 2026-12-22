# tests/api/test_auth_api.py
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock # For mocking async functions
from app.core import security
from app.core.config import settings
from app.crud import crud_user
from app.models.user import UserCreateFromGoogle
from app.schemas.user import User as DBUser # SQLAlchemy model for DB checks
from fastapi import HTTPException

# Mock payload for a new user from Google
NEW_USER_GOOGLE_PAYLOAD = {
    "sub": "new_google_user_id_123",
    "play_games_player_id": "new_google_user_id_123",
    "email": "new.user@example.com",
    "email_verified": True,
    "name": "New Google User",
    "picture": "http://example.com/newpic.jpg",
    "iss": "accounts.google.com",
    "aud": settings.GOOGLE_CLIENT_ID,
    "exp": 9999999999
}

# Mock payload for an existing user from Google
EXISTING_USER_GOOGLE_ID = "existing_google_user_id_456"
EXISTING_USER_EMAIL = "existing.user@example.com"
EXISTING_USER_GOOGLE_PAYLOAD = {
    "sub": EXISTING_USER_GOOGLE_ID,
    "play_games_player_id": "new_google_user_id_1234",
    "email": EXISTING_USER_EMAIL,
    "email_verified": True,
    "name": "Existing Google User",
    "picture": "http://example.com/existingpic.jpg",
    "iss": "accounts.google.com",
    "aud": settings.GOOGLE_CLIENT_ID,
    "exp": 9999999999
}


def test_link_device_new_user(client: TestClient, mocker, db_session): # db_session to check DB state
    # Mock the external Google token verification
    # Mock app.core.security.verify_google_id_token AS IT IS USED by the auth endpoint
    # The endpoint itself calls await verify_google_id_token(...)
    mock_verify = mocker.patch(
        "app.api.auth.verify_google_id_token", # Path to where it's *called* or imported
        # If app.api.auth.py has "from app.core.security import verify_google_id_token",
        # then "app.api.auth.verify_google_id_token" is the correct path to mock.
        # If it has "import app.core.security" and calls "app.core.security.verify_google_id_token",
        # then that's the path. Let's assume the former for now.
        new_callable=AsyncMock, # It's an async function
        return_value=NEW_USER_GOOGLE_PAYLOAD
    )


    response = client.post(
        f"{settings.API_V1_STR}/auth/google/link-device",
        json={"google_id_token": "fake_new_user_google_token"}
    )
    assert response.status_code == 200 # Or 201 if you prefer for creation
    data = response.json()
    assert data["email"] == NEW_USER_GOOGLE_PAYLOAD["email"]
    assert data["username"] == NEW_USER_GOOGLE_PAYLOAD["name"]

    # Verify user was created in DB
    user_in_db = db_session.query(DBUser).filter(DBUser.google_id == NEW_USER_GOOGLE_PAYLOAD["sub"]).first()
    assert user_in_db is not None
    assert user_in_db.email == NEW_USER_GOOGLE_PAYLOAD["email"]


def test_link_device_existing_user(client: TestClient, mocker, db_session):
    # 1. Pre-populate the database with an existing user
    from app.crud.crud_user import create_user_from_google_info
    from app.models.user import UserCreateFromGoogle

    existing_user_create = UserCreateFromGoogle(
        google_id=EXISTING_USER_GOOGLE_ID,
        email=EXISTING_USER_EMAIL,
        username="PreExisting User", # Initial username
        profile_pic_url="http://example.com/initial.jpg"
    )
    create_user_from_google_info(db_session, user_in=existing_user_create, commit_db=False)

    # 2. Mock Google verification to return this existing user's details
    mocker.patch(
        "app.api.auth.verify_google_id_token",
        AsyncMock(return_value=EXISTING_USER_GOOGLE_PAYLOAD) # Google might return updated name/pic
    )

    response = client.post(
        f"{settings.API_V1_STR}/auth/google/link-device",
        json={"google_id_token": "fake_existing_user_google_token"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["email"] == EXISTING_USER_GOOGLE_PAYLOAD["email"]
    # Username might have been updated if logic for that exists in endpoint
    # For now, it would be the one from EXISTING_USER_GOOGLE_PAYLOAD if create_user_from_google_info updates it,
    # or the one from update_user_login_info
    assert "last_login_at" in data # Check if last_login_at was updated

    user_in_db = db_session.query(DBUser).filter(DBUser.google_id == EXISTING_USER_GOOGLE_ID).first()
    assert user_in_db is not None
    assert user_in_db.last_login_at is not None


def test_link_device_invalid_google_token(client: TestClient, mocker):
    mocker.patch(
        "app.api.auth.verify_google_id_token",
        AsyncMock(side_effect=HTTPException(status_code=401, detail="Invalid Google Token Mocked"))
    )
    response = client.post(
        f"{settings.API_V1_STR}/auth/google/link-device",
        json={"google_id_token": "invalid_google_token"}
    )
    assert response.status_code == 401


def test_read_users_me_authenticated(client: TestClient, db_session):
    user = crud_user.create_user_from_google_info(db_session, user_in=UserCreateFromGoogle(
        google_id=NEW_USER_GOOGLE_PAYLOAD["sub"],
        email=NEW_USER_GOOGLE_PAYLOAD["email"],
        username=NEW_USER_GOOGLE_PAYLOAD["name"],
    ))
    # Protected routes take the backend's own token, not a Google ID token.
    headers = {"Authorization": f"Bearer {security.create_access_token({'sub': str(user.id)})}"}

    response = client.get(f"{settings.API_V1_STR}/auth/users/me", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == user.id
    assert data["email"] == NEW_USER_GOOGLE_PAYLOAD["email"]

def test_read_users_me_unauthenticated(client: TestClient):
    response = client.get(f"{settings.API_V1_STR}/auth/users/me")
    assert response.status_code == 401 # Depends on how OAuth2PasswordBearer handles missing token
                                      # It might be 403 if it's caught by FastAPI as missing auth
                                      # TestClient usually makes it 401 if scheme is enforced

def test_pgs_login_is_gone(client):
    """The route could never succeed: it used a removed model and an undefined setting."""
    response = client.post("/api/v1/auth/pgs-login", json={"server_auth_code": "x"})
    assert response.status_code == 404
