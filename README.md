# Echo Employment Agency

A communications and tasks interface for Krish. He talks to **Claude Krish**, his project manager, who runs a small team of four subagents, and follows the work as tickets.

The wider design notes, principles and open questions are in [MASTERREADME.md](MASTERREADME.md).

## The screens

| Screen | What it does |
| --- | --- |
| **The Board Room** | Krish's conversation with Claude Krish. **On the Table**, at the right, lists what needs Krish, what is blocked, what is being worked on and what is next. |
| **Chat Room** | A direct chat with each subagent, group chats Krish starts himself, and the chats the agents have with each other. |
| **Tickets** | Four panes (To do, Working, In review, Done) with sub tasks, search, filters, grouping by parent and a ticket page with its history. |
| **Usage** | Choose the exact model each agent runs on, add models to the list, and see runs and tokens by agent, day and week. |
| **Help** | How the screens work, who is on the team, and the update log. |

## The team

| Agent | Role |
| --- | --- |
| Claude Krish | Project manager. Turns requests into tickets, hands them out and brings back decisions and blockers. |
| Developer | Plans the change. |
| Implementer | Makes the change in a restricted workspace and attaches the evidence. |
| QA Reviewer | Checks every deliverable against its acceptance criteria. Never reviews its own work. |
| Documenter | Writes down what was decided and done. |

None of these is one of the agents already running on Krish's own board.

## Run it

```bash
scripts/setup.sh     # once: a private Python environment in .venv/
scripts/start.sh     # then open http://127.0.0.1:8770
```

It listens on this machine only and has no sign-in yet. The first start creates `data/echo.sqlite3` with sample content; delete that file to start again.

```bash
.venv/bin/python -m unittest discover -s tests/integration -v     # the tests
```

## What is built and what is not

- **Built:** the five screens, the API behind them (FastAPI and SQLite) and tests for its rules.
- **Not connected yet:** the agents. A message Krish sends is saved and shows as waiting. The conversations, tickets and usage are sample content.
- **Not built yet:** sign-in.

Decisions are recorded in [docs/DECISIONS.md](docs/DECISIONS.md) and releases in [docs/changelog.json](docs/changelog.json), which the Help screen shows.

## Layout

| Path | What is in it |
| --- | --- |
| `frontend/` | The interface: `index.html`, `css/app.css` and plain JavaScript modules in `js/`. No build step. |
| `backend/app/` | The API: `api/routes`, `services` (the rules), `schemas`, `db` (tables and sample content). |
| `docs/` | Decisions, the update log and the planning documents. |
| `tests/integration/` | API tests. |
| `scripts/` | `setup.sh` and `start.sh`. |
