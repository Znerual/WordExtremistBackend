# tests/core/test_secrets.py
import logging
import os
import subprocess
import sys

import pytest
from starlette.websockets import WebSocketDisconnect

from app.core import security
from app.crud import crud_user

TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"


def _import_app(tmp_path, **env):
    environment = {k: v for k, v in os.environ.items() if k not in ("ENVIRONMENT", "JWT_SECRET_KEY")}
    environment.update(env, POSTGRES_DATABASE_URL=f"sqlite:///{tmp_path}/app.db",
                       PYTHONPATH=os.getcwd())
    # Run in an empty directory so that a developer's .env file is not read.
    return subprocess.run([sys.executable, "-c", "import app.main"], cwd=tmp_path, env=environment,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("env", [{}, {"JWT_SECRET_KEY": ""}])
def test_refuses_to_start_without_a_real_jwt_secret(tmp_path, env):
    result = _import_app(tmp_path, **env)
    assert result.returncode != 0
    assert "JWT_SECRET_KEY" in result.stderr


@pytest.mark.parametrize("env", [{"ENVIRONMENT": "development"}, {"JWT_SECRET_KEY": "k" * 48}])
def test_starts_in_development_or_with_a_secret(tmp_path, env):
    result = _import_app(tmp_path, **env)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("logger_name, message, args", [
    ("uvicorn.error", '%s - "WebSocket %s" [accepted]', ("127.0.0.1:1", f"/ws/game/g?token={TOKEN}")),
    ("uvicorn.access", '%s - "%s %s HTTP/%s" %d', ("127.0.0.1:1", "GET", f"/ws/game/g?a=1&token={TOKEN}", "1.1", 403)),
    ("websockets.server", "< GET %s HTTP/1.1", (f"/ws/game/g?token={TOKEN}",)),
    ("app.anything", f"url was ws://host/ws/game/g?token={TOKEN}", ()),
])
def test_tokens_are_removed_from_log_records(logger_name, message, args):
    records = []

    class Keep(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger(logger_name)
    handler, level = Keep(), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        logger.info(message, *args)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    assert TOKEN not in records[0].getMessage()
    assert "token=[redacted]" in records[0].getMessage()
    assert len(records[0].args or ()) == len(args)  # uvicorn's access formatter unpacks them


def test_websocket_accepts_the_token_in_the_authorization_header(client, db_session):
    user = crud_user.create_user_admin(db_session, user_data={"username": "w", "play_games_player_id": "w-pgs"})
    token = security.create_access_token({"sub": str(user.id)})
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws/game/missing", headers={"Authorization": f"Bearer {token}"}) as ws:
            ws.receive_json()
    assert closed.value.reason == "Game not found or already cleaned up"
