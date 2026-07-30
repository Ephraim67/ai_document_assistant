### DocAssist Local Setup

Complete, ordered commands to get from a fresh clone to a working system. Written for Windows (cmd.exe) since that's the primary dev environment; macOS/Linux equivalents are noted where they differ.

### Prerequisites

- Python 3.11+ (3.12 recommended)
- Docker Desktop
- A funded OpenAI API key (embeddings and chat completions cost real money, but at this scale it's fractions of a cent per question)

### 1. Clone and create the virtual environment

```cmd
cd C:\Users\DELL\ai_document_assistant
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Configure environment variables

```cmd
copy .env.example .env
```

Open `.env` and fill in at minimum:
- `OPENAI_API_KEY` your real, funded key
- `JWT_SECRET`  generate one:
  ```cmd
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```

**Every port lives in `.env` and nowhere else.** `docker-compose.yml`
and `app/config.py` both read the same variable names
(`POSTGRES_PORT`, `MINIO_API_PORT`, `MINIO_CONSOLE_PORT`,
`REDIS_PORT`) — change a port once here, and both the containers'
exposed port and the app's connection string update together on next
restart. There is no other file to edit for a port change.

The defaults use **55432** for Postgres, not the standard 5432. This
is deliberate: a locally installed native Postgres service silently
claiming 5432 (or even 5433) is a real conflict this project hit
during development (see Troubleshooting below). If 55432 is also
taken on your machine, check first:

```cmd
netstat -ano | findstr :55432
```

If that returns nothing, you're clear. If it's taken, pick any other
free port and change only `POSTGRES_PORT` in `.env`.

## 3. Start infrastructure (Postgres, MinIO, Redis)

```cmd
docker compose up -d
docker ps
```

Confirm all three show `healthy`: `docassist-db`, `docassist-minio`,
`docassist-redis`. If a container's port mapping doesn't match what
you set in `.env`, it means Compose was started before `.env` was
saved — run `docker compose down` then `docker compose up -d` again
to pick up the change.

## 4. Apply database migrations

```cmd
alembic upgrade head
```

Run this once now, and again every time you pull a change that adds a
new migration file.

## 5. Start the application three long-running processes

Each of these runs in its **own terminal window**, left open for the
rest of your session. This mirrors how it runs in production
(separate processes/containers) nothing conceptually different
here, just three terminals on one laptop instead of three containers.

**Terminal A — the API server:**
```cmd
cd C:\Users\DELL\ai_document_assistant
venv\Scripts\activate
uvicorn app.main:app --reload
```
Wait for `Application startup complete.`

**Terminal B — the background worker:**
```cmd
cd C:\Users\DELL\ai_document_assistant
venv\Scripts\activate
arq app.worker.WorkerSettings
```
This is what actually processes uploaded documents. **Skipping this
terminal is the single most common cause of a document stuck at
`processing` forever** the upload succeeds and the job waits
patiently in Redis, but nothing is watching the queue.

**Terminal C — the frontend:**
```cmd
cd C:\Users\DELL\ai_document_assistant\frontend
python -m http.server 5500
```
Then open **http://localhost:5500**. (Or skip this terminal and just
double-click `frontend/index.html` — either works.)

## 6. Verify everything is wired together

In a **fourth** terminal (or reuse one after confirming its long-running
process is up):

```cmd
cd C:\Users\DELL\ai_document_assistant
venv\Scripts\activate
python test_smoke.py
```

Expect the full pass count at the end with `0 failed`. This exercises
health, auth, upload → ingestion → ready, `/ask` with real citations,
and multi-user isolation if any of Terminals A/B/infrastructure
aren't wired correctly, this is what will catch it.

Also useful for ongoing development:
```cmd
pytest                    :: 30 fast unit tests, no infra needed
python eval\eval_harness.py --live   :: recall/groundedness/cost eval
```

## Troubleshooting

These are real issues hit during development, not hypothetical ones —
if you see the symptom, this is almost certainly the cause.

**Symptom: `asyncpg.exceptions.InvalidPasswordError` or connection
refused on startup.**
Something else is listening on the port you configured usually a
native Postgres install claiming it silently. Check:
```cmd
netstat -ano | findstr :55432
```
If more than one PID shows up, or `tasklist /FI "PID eq <pid>"` shows
`postgres.exe`, change `POSTGRES_PORT` in `.env` to something else
(try `56432`, or anything `netstat` confirms is free), then
`docker compose down && docker compose up -d`.

**Symptom: uploaded document stays at `status: "processing"`
forever, `error: null`.**
Terminal B (the arq worker) isn't running, or was started *after* the
upload. arq jobs are durable they wait in Redis so simply
starting the worker now will pick up the stuck job within seconds.
Always start Terminal B before uploading anything.

**Symptom: ingestion fails with `insufficient_quota` or a 429 from
OpenAI.**
Your `OPENAI_API_KEY` has no billing credit. Add funds at
platform.openai.com, or switch providers (see the embedding-model
notes in `app/config.py`).

**Symptom: `/ask` or ingestion hangs the first time you run it, no
error.**
`tiktoken` (used for prompt-token counting) downloads its vocabulary
file from a Microsoft-hosted CDN on first use and caches it locally this needs one-time outbound internet access. On a machine with
normal internet this is invisible; on a locked-down network, token
counting falls back to a character-based estimate automatically (see
`app/services/token_budget.py`), so this should self-resolve rather
than truly hang if it's truly hanging, check firewall/proxy rules
for outbound HTTPS.

**Symptom: browser shows CORS errors in the console.**
Confirm `uvicorn` is actually running and reachable at
`http://localhost:8000` the frontend's `API_BASE` constant in
`frontend/index.html` must match wherever the API is actually
listening.
