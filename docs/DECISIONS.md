# Decisions

Dated records of what was decided and why. Newest first.

## 2026-11-27 · Versions: this release is 1.0.0, and a full version means a major improvement

**Decision.** The first release is v1.0.0. A major version (2.0.0) is for a major improvement, such as a new agent or new infrastructure. A feature or a small improvement raises the minor number (1.1.0), and a fix raises the patch number (1.0.1). Every release gets an entry at the top of `docs/changelog.json`, which the Help screen shows.

## 2026-11-27 · The interface comes first, and it stays apart from Krish's board

**Decision.** Build the interface with sample content first. It does not read from or post to Krish's existing team board, and it does not reuse the names of the agents already running there.

**Why.** Anything the interface posted could appear on a board that is in daily use. Connecting comes later, once the screens are agreed and the way to connect has been agreed with Krish.

## 2026-11-27 · One manager and four role-based subagents

**Decision.** Claude Krish is the project manager. The four subagents are the roles already proposed in `agents/`: Developer, Implementer, QA Reviewer and Documenter.

**Why.** It matches the "one supervised agent first, then scale" principle in the master README, and a ticket's reviewer is always a different agent from its owner.

## 2026-11-27 · Stack: plain HTML and JavaScript, FastAPI, SQLite

**Decision.** The front end is plain HTML, CSS and JavaScript modules with no build step. The back end is FastAPI on SQLite and listens on 127.0.0.1 only. The empty Next.js placeholders in `frontend/` were removed.

**Why.** Nothing needs a build or a database server yet, so there is nothing to install or run besides Python.

## 2026-11-27 · No sign-in yet

**Decision.** There is no sign-in. The server accepts connections from this machine only.

**Why.** One person uses it, on one machine, with sample data. Sign-in is added before it is reachable from anywhere else.

## 2026-11-27 · Documentation folder renamed to `docs/`

**Decision.** The folder `Documentation ` (with a trailing space) is now `docs/`, the name the master README already uses.
