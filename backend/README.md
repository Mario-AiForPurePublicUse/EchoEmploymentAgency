# Backend

FastAPI on SQLite. It serves the interface, the browser API (cookie sign-in), the AiNanban API (bearer tokens) and a background worker.

```
app/main.py              starts the app, the sign-in gate, plain-English error answers, serves frontend/
app/cli.py               accounts, set-password, has-passwords (used by scripts/echo.py, which Echo.command and Echo.bat start)
app/background.py        the worker: reads the support mailbox, sends approved replies, removes expired transcripts
app/api/deps.py          who is signed in, what a route requires, the Idempotency-Key
app/api/routes/          session, people, chat, calls, meetings, tasks, approvals, memory, home, usage, announcements, autopilot, models, assistants, support, ext_v1, changelog, health
app/services/            the rules: account, org, onboarding, chat, thinking, call, meeting, task, approval, memory, usage, announcement, autopilot, assistant, ticket, activity, audit, model, home
app/voice/               coordinator (who may speak), layers (direct and background), providers (audio, recognition, synthesis, avatars)
app/connectors/mail.py   the support mailbox connector (Gmail); NotConfigured until credentials exist
app/intelligence/        where a model connects (placeholder: NotConnected)
app/schemas/             what each request may contain
app/db/models.py         the tables and the triggers that keep the logs append-only
app/db/session.py        the connection, first-start setup, the 2 -> 3 upgrade
app/core/                settings, auth, policy, errors, idempotency, meta
```

The database is `data/echo.sqlite3`, created on first start. Settings are listed in the top-level README and `.env.example`.

## Rules the API enforces

- Only an account with a password and a live session reaches the browser API. The assistant API needs its own token and a scope for each call; the cookie is never accepted there.
- A task's reviewer is never its owner; it is completed only after review; it cannot be blocked without a reason.
- Private and shared conversations and memories are kept apart in the services.
- An approval is decided once and used once, for the action it was approved for. No reply leaves Echo without one.
- Feature development and release each need a person's approval. A decision on an approval's gate moves the feature.
- A meeting transcript is written only while everyone in the call agrees; audio is never recorded.
- A proposal from a meeting is a proposal until a person confirms it; a task exists only when a person creates it.
- The activity log, the decision log and the assistant audit cannot be changed or removed.
- A request repeated with the same `Idempotency-Key` (browser) or `request_id` (assistant) runs once.

## Run and test

```bash
./Echo.command                                                                  # Windows: Echo.bat
.venv/bin/python -m unittest discover -s tests/integration                      # Windows: .venv\Scripts\python.exe
.venv/bin/python -m unittest discover -s tests/unit -p 'test_coordinator.py'
```

To run the server directly: `.venv/bin/uvicorn app.main:app --app-dir backend`.
