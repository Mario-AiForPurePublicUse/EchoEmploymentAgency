# Backend

FastAPI on SQLite. It serves the interface and the API behind it. Every `/api` call except sign-in and the health check needs a signed-in session.

```
app/main.py              starts the app, sign-in gate, plain-English error answers, serves frontend/
app/cli.py               accounts, set-password, has-passwords (used by scripts/echo.py)
app/api/deps.py          who is signed in, what a route requires, the Idempotency-Key
app/api/routes/          one file per area: session, people, chat, tasks, approvals, memory, home, models, changelog, health
app/services/            the rules: account, org, chat, task, approval, memory, activity, home, model
app/intelligence/        where a model connects to Claude Krish (placeholder: NotConnected)
app/schemas/             what each request may contain
app/db/models.py         the tables and the triggers that keep the logs append-only
app/db/seed.py           Krish, Claude Krish, and sample content for a fresh database
app/db/session.py        the connection, first-start setup, schema version check
app/core/                settings, auth, policy (roles, ranks, task states, sensitive actions), errors, idempotency
```

The database is `data/echo.sqlite3` and is created on first start. `ECHO_DB` uses another file; `ECHO_SAMPLE=0` leaves a new database without sample content.

## Rules the API enforces

- Only an account with a password and a live session gets in. Five wrong tries in 60 seconds slow further tries.
- A task's reviewer is never its owner. It is completed only after review. It cannot be blocked without a reason.
- Private and shared conversations and memories are kept apart in the services.
- An approval is decided once, and an approved action can be carried out once, and only for the action approved.
- The activity log and the decision log cannot be changed or removed.
- A request repeated with the same `Idempotency-Key` runs once; the same key for a different request is refused.
- A change of models is saved completely or not at all, and a model in use cannot be removed.

The routes are listed in [../docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).

## Run and test

From the repository root:

```bash
scripts/start.sh                                              # Windows: scripts\start.cmd
.venv/bin/python -m unittest discover -s tests/integration    # Windows: .venv\Scripts\python.exe
```

To run the server directly: `.venv/bin/uvicorn app.main:app --app-dir backend`.
