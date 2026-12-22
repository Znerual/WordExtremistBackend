# Word Extremist backend

Server of a two-player word game. Players take turns replacing a word in a sentence according to a
prompt ("More extreme"), and Gemini judges each word. The Android client is in the
WordExtremistFrontend repository.

## Architecture

FastAPI application with PostgreSQL.

| Path | Content |
| --- | --- |
| `app/api/auth.py` | Device login, Google account linking, profiles, picture upload |
| `app/api/matchmaking.py` | Queue that clients poll; a bot joins after about 15 to 30 seconds |
| `app/api/websockets.py` | The running game: `/ws/game/{game_id}`, turn timers, bot turns |
| `app/api/game_data.py` | Sentence prompts |
| `app/api/admin.py`, `monitoring.py`, `app/templates/` | Admin pages under `/admin/` |
| `app/services/` | Game rules, matchmaking, bot, word validation |
| `app/schemas/` | SQLAlchemy models |
| `app/models/` | Pydantic models |

Waiting players and running games are held in memory. Run one server process only; a restart ends
all running games.

A client logs in with `POST /api/v1/auth/device-login`, polls `GET /api/v1/matchmaking/find` until it
is `matched`, then opens the websocket with `Authorization: Bearer <token>`. The server sends
`game_setup_ready`, the client answers `client_ready` before each round, and sends `submit_word` or
`send_emoji` while playing. The server enforces the turn time. The interactive API description is
at `/docs`.

## Setup

Needs Python 3.12 or newer and PostgreSQL.

```bash
docker run -d --name word_extremist_db -e POSTGRES_PASSWORD=password \
    -e POSTGRES_DB=word_extremist_db -p 127.0.0.1:5432:5432 postgres:15

uv venv --python 3.12
uv pip install -r requirements.txt

cp .env.example .env    # then edit it
uv run --no-project uvicorn app.main:app --reload --host 0.0.0.0
```

In `.env`:

- `JWT_SECRET_KEY`: the server does not start without it unless `ENVIRONMENT=development`.
- `POSTGRES_DATABASE_URL`: for the container above,
  `postgresql://postgres:password@localhost:5432/word_extremist_db`.
- `GEMINI_API_KEY`: without it only words already judged in the database are accepted.
- `GEMINI_TIMEOUT_SECONDS` (10): longest wait for one answer of the judge.
- `DEVICE_LOGIN_LIMIT` (10), `ADMIN_LOGIN_LIMIT` (5), `LOGIN_LIMIT_WINDOW_SECONDS` (300): see below.
- `STATIC_FILES_BASE_URL`: the address under which clients reach this server.

Other settings and their defaults are in `app/core/config.py`.

If a word cannot be judged (error, timeout, unreadable answer), the player is not charged a mistake
and gets the remaining turn time back, at most `JUDGE_RETRIES_PER_TURN` (3) times per turn and at
least `JUDGE_RETRY_MIN_SECONDS` (5). A turn that runs out after such a failure passes to the
opponent without a mistake. A bot's word is accepted unchecked in that case.

The server creates missing tables when it starts.

### Login rate limit

Within the window, one client address may cause `DEVICE_LOGIN_LIMIT` failed device logins or new
accounts, and `ADMIN_LOGIN_LIMIT` failed admin logins. Further attempts get status 429 with
`Retry-After`. Successful logins of existing accounts are not counted. A limit of 0 switches it off.
The counters are in memory and start empty after a restart.

Behind a reverse proxy all clients share the proxy's address unless uvicorn trusts its
`X-Forwarded-For`: set `FORWARDED_ALLOW_IPS` (or `--forwarded-allow-ips`) to the proxy's address (a real environment variable; uvicorn does not read `.env`).
uvicorn trusts `127.0.0.1` by default. Never set it to `*` on a server that clients reach directly.

### Administrator and prompts

A game needs sentence prompts. Add them on `/admin/sentence-prompts`, which needs a user with an
e-mail address, a password hash and the superuser flag. Create the hash with

```bash
uv run --no-project python scripts/generate_user_password_hash.py 'your-password'
```

and insert the user:

```sql
INSERT INTO users (email, username, hashed_password, is_superuser, is_active, is_bot,
                   play_games_player_id, level, experience, words_count)
VALUES ('admin@example.com', 'admin', '<hash>', true, true, false, 'admin', 1, 0, 0);
```

`scripts/generate_content.py` generates prompts with Gemini and posts them to the running server. It
logs in with the `ADMIN_EMAIL` and `ADMIN_PASSWORD` environment variables.

### Database migrations

There is no initial migration: a new database gets its tables from the server start. Set
`sqlalchemy.url` in `alembic.ini` to your database, then mark a new database as current:

```bash
uv run --no-project alembic stamp head
```

For an existing database run `uv run --no-project alembic upgrade head`. After changing a model:
`uv run --no-project alembic revision --autogenerate -m "description"`.

## Docker

```bash
docker build -t word-extremist-backend .
docker run --env-file .env -p 8000:8000 word-extremist-backend
```

`.env` is not part of the image. Inside the container `localhost` is the container itself, so point
`POSTGRES_DATABASE_URL` at a host it can reach. Uploaded pictures (`/app/static`) and logs
(`/app/logs`) are lost with the container unless you mount volumes there.

In production put the server behind HTTPS. The admin cookie is not marked `Secure`.

## Tests

```bash
uv pip install -r test_requirements.txt
uv run --no-project pytest
```

The tests use temporary SQLite databases and no Gemini key, so they need neither PostgreSQL nor
network access. `tests/e2e/` starts the server on a random local port. Two tests of the admin page
scripts are skipped if `node` is not installed.
