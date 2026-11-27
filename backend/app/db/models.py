"""The database layout. SQLite, created on first start.

Private and shared information are kept apart: a channel or a memory is either private (only the people in it)
or shared. The two logs are append-only: the triggers at the end refuse any change or removal.
"""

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
  kind TEXT NOT NULL CHECK(kind IN ('human','agent')),     -- shown as the employee type
  job_title TEXT NOT NULL DEFAULT '',
  rank TEXT NOT NULL,                                       -- organizational rank. Not an account permission.
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','away','offline')),
  reports_to TEXT REFERENCES people(id),                    -- who they report to; empty for the top of the chart
  responsibilities TEXT NOT NULL DEFAULT '[]',              -- JSON list of sentences
  permissions TEXT NOT NULL DEFAULT '[]',                   -- JSON list of sentences describing what they may do
  summary TEXT NOT NULL DEFAULT '',
  color TEXT NOT NULL DEFAULT '#6B7C78',
  picture TEXT NOT NULL DEFAULT '',                         -- a small image as a data URL, or empty
  model_id TEXT REFERENCES models(id) ON UPDATE CASCADE     -- the model an agent runs on
);

CREATE TABLE IF NOT EXISTS users(
  login TEXT PRIMARY KEY,                -- what is typed to sign in, in lower case
  person_id TEXT NOT NULL UNIQUE REFERENCES people(id),
  role TEXT NOT NULL CHECK(role IN ('admin')),              -- the account permission. Separate from rank.
  password_hash TEXT NOT NULL DEFAULT '',                   -- empty until the set-password script sets one
  session_days INTEGER NOT NULL DEFAULT 7 CHECK(session_days IN (1,7,30)),
  enter_sends INTEGER NOT NULL DEFAULT 1                    -- 1: Enter sends a message. 0: Command or Control with Enter sends.
);

CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY,                   -- public id, shown in the list of sessions
  user_login TEXT NOT NULL REFERENCES users(login),
  token_hash TEXT NOT NULL UNIQUE,       -- SHA-256 of the secret in the cookie; the secret itself is never stored
  created_at TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  address TEXT NOT NULL DEFAULT '',
  agent TEXT NOT NULL DEFAULT '',        -- for example: Chrome on Windows
  revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS channels(
  id TEXT PRIMARY KEY,                   -- board:<person>
  kind TEXT NOT NULL CHECK(kind IN ('board')),
  visibility TEXT NOT NULL CHECK(visibility IN ('private','shared')),
  name TEXT NOT NULL DEFAULT '',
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

CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,                     -- shown as TSK-0001
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'requested',                 -- requested | active | blocked | in_review | completed | cancelled
  priority TEXT NOT NULL DEFAULT 'normal',                  -- low | normal | high | critical. Separate from status.
  owner_id TEXT REFERENCES people(id),
  reviewer_id TEXT REFERENCES people(id),
  parent_id INTEGER REFERENCES tasks(id),
  blocker TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL REFERENCES people(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals(
  id INTEGER PRIMARY KEY AUTOINCREMENT,                     -- shown as APR-0001
  action TEXT NOT NULL,                                     -- one of the sensitive actions in policy.py
  summary TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '',
  requested_by TEXT NOT NULL REFERENCES people(id),
  task_id INTEGER REFERENCES tasks(id),
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','declined')),
  requested_at TEXT NOT NULL,
  decided_at TEXT,
  decided_by TEXT REFERENCES people(id),
  note TEXT NOT NULL DEFAULT '',
  consumed_at TEXT                                          -- set once when an approved action is carried out. It can only happen once.
);

CREATE TABLE IF NOT EXISTS memory(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id TEXT NOT NULL REFERENCES people(id),             -- whose memory it is
  scope TEXT NOT NULL CHECK(scope IN ('private','shared')),
  kind TEXT NOT NULL CHECK(kind IN ('fact','preference','decision','note')),
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT '',                          -- where it came from, for example a task or message
  created_by TEXT NOT NULL REFERENCES people(id),
  created_at TEXT NOT NULL,
  forgotten_at TEXT,
  forgotten_by TEXT REFERENCES people(id)
);

CREATE TABLE IF NOT EXISTS activity_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  actor_id TEXT NOT NULL,                                   -- a person's id, or 'system'
  kind TEXT NOT NULL,
  subject_type TEXT NOT NULL,                               -- task | approval | person | memory | account | ...
  subject_id TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS activity_by_subject ON activity_log(subject_type, subject_id, id);

CREATE TABLE IF NOT EXISTS decision_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  decided_by TEXT NOT NULL REFERENCES people(id),
  kind TEXT NOT NULL,                                       -- approval | task_review | ...
  subject_type TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  decision TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS idempotency(
  key TEXT PRIMARY KEY,                  -- the request ID the browser sent
  action TEXT NOT NULL,
  result TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TRIGGER IF NOT EXISTS activity_log_no_update BEFORE UPDATE ON activity_log
BEGIN SELECT RAISE(ABORT, 'The activity log can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS activity_log_no_delete BEFORE DELETE ON activity_log
BEGIN SELECT RAISE(ABORT, 'The activity log can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS decision_log_no_update BEFORE UPDATE ON decision_log
BEGIN SELECT RAISE(ABORT, 'The decision log can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS decision_log_no_delete BEFORE DELETE ON decision_log
BEGIN SELECT RAISE(ABORT, 'The decision log can only be added to.'); END;
"""
