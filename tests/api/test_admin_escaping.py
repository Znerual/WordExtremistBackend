# tests/api/test_admin_escaping.py
"""Player-controlled text (words, user names) must never become markup on admin pages."""
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser

import pytest

from app.api import deps
from app.core import security
from app.crud import crud_user

PAYLOAD = "<img src=x onerror=alert(1)>"

# Runs a page's inline scripts against a stub DOM and prints every innerHTML assignment.
NODE_HARNESS = """
const written = [];
const element = () => new Proxy({}, {
    get: (t, k) => k in t ? t[k] : (k === 'getContext' || k === 'addEventListener') ? () => ({}) : '',
    set: (t, k, v) => { if (k === 'innerHTML') written.push(v); t[k] = v; return true; },
});
global.document = { getElementById: element, querySelector: element, querySelectorAll: () => [], addEventListener: () => {} };
global.window = { location: { search: '', pathname: '/' } };
%(scripts)s
(async () => { %(call)s; process.stdout.write(JSON.stringify(written)); })();
"""


@pytest.fixture
def admin_client(client, db_session):
    admin = crud_user.create_user_admin(db_session, user_data={
        "username": "admin", "play_games_player_id": "admin-pgs", "is_superuser": True,
    })
    client.cookies.set(deps.ACCESS_TOKEN_COOKIE_NAME, security.create_access_token({"sub": str(admin.id)}))
    yield client
    client.cookies.clear()


def _run_page_script(client, path, call):
    page = client.get(path, headers={"accept": "text/html"}).text
    scripts = "\n".join(re.findall(r"<script>(.*?)</script>", page, re.S))
    result = subprocess.run(["node", "-e", NODE_HARNESS % {"scripts": scripts, "call": call}],
                            capture_output=True, text=True, timeout=30, check=True)
    return "".join(json.loads(result.stdout))


@pytest.mark.skipif(not shutil.which("node"), reason="needs node to execute the page script")
def test_live_log_view_escapes_every_field(admin_client):
    fields = ("level", "logger", "line", "timestamp", "message", "exc_info", "function", "module",
              "taskName", "thread_name")
    data = {"logs": {PAYLOAD: [{name: PAYLOAD for name in fields}]}, "total_groups": 1, "total_pages": 1, "page": 1}
    for payload_data in (data, {"error_message": PAYLOAD}):
        html = _run_page_script(admin_client, "/admin/logs", f"renderLogs({json.dumps(payload_data)})")
        assert "&lt;img" in html
        assert "<img" not in html


@pytest.mark.skipif(not shutil.which("node"), reason="needs node to execute the page script")
def test_monitoring_tables_escape_messages(admin_client):
    data = {
        "kpi_stats": {}, "level_distribution": [],
        "frequent_errors": [{"count": 1, "message": PAYLOAD}],
        "alerts": [{"timestamp": "2026-01-01T00:00:00Z", "level": PAYLOAD, "message": PAYLOAD}],
        "historical_stats": {"player_activity": [], "game_health": [], "system_performance": []},
    }
    call = f"global.fetch = async () => ({{ok: true, status: 200, json: async () => ({json.dumps(data)})}}); await fetchData()"
    html = _run_page_script(admin_client, "/admin/monitoring", call)
    assert "&lt;img" in html
    assert "<img" not in html


def test_user_name_cannot_break_out_of_delete_handler(admin_client, db_session):
    username = "x'); alert(document.cookie); ('"
    crud_user.create_user_admin(db_session, user_data={"username": username, "play_games_player_id": "evil-pgs"})
    page = admin_client.get("/admin/users").text

    handlers = []

    class Collector(HTMLParser):
        def handle_starttag(self, tag, attrs):
            handlers.extend(value for name, value in attrs
                            if name == "onclick" and value.startswith("confirmDelete"))

    Collector().feed(page)
    assert handlers
    # The HTML parser has already decoded entities: this is what the browser would execute.
    assert not any("'); alert(" in handler for handler in handlers)
