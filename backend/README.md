# Backend

FastAPI on SQLite. It serves the interface and the API behind it, on 127.0.0.1 only, with no sign-in yet.

```
app/main.py              starts the app, turns errors into readable answers, serves frontend/
app/api/routes/          one file per area: agents, models, chat, tasks, usage, changelog, health
app/services/            the rules: chat_service, task_service, agent_service, usage_service
app/schemas/             what each request may contain
app/db/models.py         the tables
app/db/seed.py           sample content for a fresh database
app/db/session.py        the connection, and first-start setup
app/core/                paths and settings, the current user, errors
```

The database is `data/echo.sqlite3` and is created on first start. Set `ECHO_DB` to use another file.

## Rules the API enforces

- A ticket's reviewer is never its owner, and both are agents.
- A ticket cannot be blocked without a reason.
- Krish answers a ticket that is waiting for him; the answer also goes to Claude Krish in the Board Room.
- A group chat has between 2 and 10 members, counting Krish, and an archived one is read-only.
- A change of models is saved completely or not at all, and a model in use cannot be removed.

## Routes

`GET /api/people` · `GET /api/channels` · `POST /api/channels` · `GET|POST /api/channels/{id}/messages` · `POST /api/channels/{id}/members` · `POST /api/channels/{id}/archive` · `GET|POST /api/tickets` · `GET|PATCH /api/tickets/{id}` · `POST /api/tickets/{id}/comments` · `POST /api/tickets/{id}/decision` · `GET /api/board/table` · `GET|POST /api/models` · `DELETE /api/models/{id}` · `PUT /api/agents/models` · `GET /api/usage` · `GET /api/changelog` · `GET /api/health`
