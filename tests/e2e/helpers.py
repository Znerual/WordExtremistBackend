# tests/e2e/helpers.py
"""A player as the Android app behaves towards the server."""
import json

import httpx
import pytest
from websockets.sync.client import connect

from app.core import security


class Player:
    def __init__(self, address, user_id):
        self.address, self.id = address, user_id
        self.token = security.create_access_token({"sub": str(user_id)})
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.socket = None

    def find_match(self):
        response = httpx.get(f"http://{self.address}/api/v1/matchmaking/find", headers=self.headers, timeout=10)
        response.raise_for_status()
        return response.json()

    def join(self, game_id):
        # The query parameter is what installed app versions send.
        self.socket = connect(f"ws://{self.address}/ws/game/{game_id}?token={self.token}", open_timeout=10)

    def send(self, action_type, **payload):
        self.socket.send(json.dumps({"action_type": action_type, "payload": payload}))

    def expect(self, event_type, timeout=5):
        message = json.loads(self.socket.recv(timeout=timeout))
        assert message["type"] == event_type, message
        return message.get("payload")

    def expect_silence(self, seconds=0.3):
        with pytest.raises(TimeoutError):
            message = self.socket.recv(timeout=seconds)
            raise AssertionError(message)

    def leave(self):
        if self.socket:
            self.socket.close()
