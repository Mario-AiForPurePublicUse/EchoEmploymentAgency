"""The database layout. SQLite, created on first start."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS models(
  id TEXT PRIMARY KEY,                  -- the exact model identifier, as the provider names it
  label TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS people(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('human','agent')),
  role TEXT NOT NULL,                   -- owner | manager | subagent
  title TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  color TEXT NOT NULL DEFAULT '#6B7C78',
  model_id TEXT REFERENCES models(id) ON UPDATE CASCADE   -- the model an agent runs on
);

CREATE TABLE IF NOT EXISTS channels(
  id TEXT PRIMARY KEY,                  -- board | dm:<a>+<b> | grp:<hex>
  kind TEXT NOT NULL CHECK(kind IN ('board','dm','group')),
  name TEXT NOT NULL DEFAULT '',
  purpose TEXT NOT NULL DEFAULT '',
  archived INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_members(
  channel_id TEXT NOT NULL REFERENCES channels(id),
  person_id TEXT NOT NULL REFERENCES people(id),
  joined_at TEXT NOT NULL,
  PRIMARY KEY(channel_id, person_id)
);

CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel_id TEXT NOT NULL REFERENCES channels(id),
  sender_id TEXT NOT NULL REFERENCES people(id),
  text TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_channel ON messages(channel_id, id);

CREATE TABLE IF NOT EXISTS tickets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',      -- todo | working | blocked | review | waiting | done | cancelled
  priority TEXT NOT NULL DEFAULT 'normal',  -- low | normal | high | critical. Separate from status.
  owner_id TEXT REFERENCES people(id),
  reviewer_id TEXT REFERENCES people(id),
  parent_id INTEGER REFERENCES tickets(id), -- a sub task points at its parent
  blocker TEXT NOT NULL DEFAULT '',         -- why it is blocked
  ask TEXT NOT NULL DEFAULT '',             -- what Krish is asked, while status is waiting
  ask_kind TEXT NOT NULL DEFAULT '',        -- decide | accept
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id INTEGER NOT NULL REFERENCES tickets(id),
  at TEXT NOT NULL,
  actor_id TEXT NOT NULL REFERENCES people(id),
  kind TEXT NOT NULL,                       -- created | status | owner | comment | decision
  text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_by_ticket ON ticket_events(ticket_id, id);

CREATE TABLE IF NOT EXISTS usage_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent_id TEXT NOT NULL REFERENCES people(id),
  model_id TEXT NOT NULL,                   -- the model the run used; not a foreign key, history stays if a model is removed
  at TEXT NOT NULL,
  input_tokens INTEGER NOT NULL,
  output_tokens INTEGER NOT NULL,
  ticket_id INTEGER REFERENCES tickets(id),
  sample INTEGER NOT NULL DEFAULT 0         -- 1 for the placeholder runs made by the seed
);

CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
