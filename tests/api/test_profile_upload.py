# tests/api/test_profile_upload.py
import pytest

from app.core import security
from app.core.config import settings
from app.crud import crud_user

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32
HTML = b"<!DOCTYPE html><script>alert(document.cookie)</script>"


@pytest.fixture
def upload(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOADS_DIR", tmp_path)
    user = crud_user.create_user_admin(db_session, user_data={
        "username": "uploader", "play_games_player_id": "uploader-pgs",
    })
    headers = {"Authorization": f"Bearer {security.create_access_token({'sub': str(user.id)})}"}

    def _upload(name, content, content_type):
        return client.patch("/api/v1/auth/users/me", headers=headers,
                            files={"profile_picture": (name, content, content_type)})

    yield _upload
    db_session.delete(user)
    db_session.commit()


def test_html_with_image_content_type_is_rejected(upload, tmp_path):
    response = upload("evil.html", HTML, "image/png")
    assert response.status_code == 400
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("content, extension", [(PNG, ".png"), (JPEG, ".jpg"), (WEBP, ".webp")])
def test_server_chooses_extension(upload, tmp_path, content, extension):
    response = upload("evil.html", content, "image/jpeg")
    assert response.status_code == 200
    assert response.json()["profile_pic_url"].endswith(extension)
    assert [p.suffix for p in tmp_path.iterdir()] == [extension]
    assert next(tmp_path.iterdir()).read_bytes() == content


def test_oversized_picture_is_rejected(upload, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 16, raising=False)
    response = upload("big.png", PNG, "image/png")
    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_static_files_cannot_run_scripts(client):
    path = settings.UPLOADS_DIR / "test-legacy-upload.html"
    path.write_bytes(HTML)
    try:
        response = client.get(f"/static/uploads/{path.name}")
    finally:
        path.unlink()
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]
