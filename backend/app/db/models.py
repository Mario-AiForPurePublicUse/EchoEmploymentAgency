"""The database layout. SQLite, created on first start.

Private and shared information are kept apart: a channel or a memory is either private (only the people in it)
or shared. The two logs are append-only: the triggers at the end refuse any change or removal.
"""

from app.core import policy

# Shared by the schema and by the version 2 -> 3 upgrade in session.py, so the two cannot drift apart.
CHANNEL_COLUMNS = """
  id TEXT PRIMARY KEY,                   -- board:<person>, direct:<person>:<person>, group:<random> or call:<number>
  kind TEXT NOT NULL CHECK(kind IN ('board','direct','group','call')),
  visibility TEXT NOT NULL CHECK(visibility IN ('private','shared')),
  name TEXT NOT NULL DEFAULT '',         -- a group chat's name; empty for the others
  created_at TEXT NOT NULL,
  archived_at TEXT                       -- an archived group chat can still be read but not written in
"""

_ROLES = ", ".join(f"'{r}'" for r in policy.ROLE_LABEL)
USER_COLUMNS = f"""
  login TEXT PRIMARY KEY,                -- what is typed to sign in, in lower case
  person_id TEXT NOT NULL UNIQUE REFERENCES people(id),
  role TEXT NOT NULL CHECK(role IN ({_ROLES})),   -- the account permission. Separate from rank.
  password_hash TEXT NOT NULL DEFAULT '',                   -- empty until the set-password script sets one
  session_days INTEGER NOT NULL DEFAULT 7 CHECK(session_days IN (1,7,30)),
  enter_sends INTEGER NOT NULL DEFAULT 1                    -- 1: Enter sends a message. 0: Command or Control with Enter sends.
"""

SCHEMA = f"""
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
  model_id TEXT REFERENCES models(id) ON UPDATE CASCADE,    -- the model an agent runs on
  fields TEXT NOT NULL DEFAULT '[]',                        -- JSON list of label and value pairs: any extra details someone wants on a profile
  onboarding_task INTEGER REFERENCES tasks(id),             -- the task the team works through to fine-tune an agent added on the platform
  origin TEXT NOT NULL DEFAULT 'internal',                  -- internal, or external for an assistant linked from outside, such as AiNanban
  voice TEXT NOT NULL DEFAULT '{{}}'                          -- JSON: provider, voice, language, speed, tone, style. Independent of the model.
);

CREATE TABLE IF NOT EXISTS users({USER_COLUMNS});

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

CREATE TABLE IF NOT EXISTS channels({CHANNEL_COLUMNS});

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

CREATE TABLE IF NOT EXISTS thinking(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel_id TEXT NOT NULL REFERENCES channels(id),
  person_id TEXT NOT NULL REFERENCES people(id),            -- whose thinking this is
  at TEXT NOT NULL,
  kind TEXT NOT NULL,                                       -- received | step | waiting | answered | call
  text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS thinking_by_channel ON thinking(channel_id, id);

CREATE TABLE IF NOT EXISTS announcements(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  kind TEXT NOT NULL,                                       -- promotion
  person_id TEXT NOT NULL REFERENCES people(id),            -- who it is about
  by_id TEXT NOT NULL REFERENCES people(id),                -- who made it happen
  text TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS praise(
  announcement_id INTEGER NOT NULL REFERENCES announcements(id),
  person_id TEXT NOT NULL REFERENCES people(id),
  at TEXT NOT NULL,
  PRIMARY KEY(announcement_id, person_id)
);

CREATE TABLE IF NOT EXISTS assistants(
  id TEXT PRIMARY KEY,                                      -- ainanban
  person_id TEXT NOT NULL UNIQUE REFERENCES people(id),     -- its profile in the organization
  owner_id TEXT NOT NULL REFERENCES people(id),             -- who in Echo answers for it
  account_ref TEXT NOT NULL DEFAULT '',                     -- the assistant's own opaque id for the user account it serves
  status TEXT NOT NULL DEFAULT 'unlinked' CHECK(status IN ('unlinked','linked','suspended','revoked')),
  scopes TEXT NOT NULL DEFAULT '[]',                        -- JSON list of what it may do: policy.ASSISTANT_SCOPES
  protocol_version TEXT NOT NULL DEFAULT '',
  app_version TEXT NOT NULL DEFAULT '',
  device TEXT NOT NULL DEFAULT '',
  registered_at TEXT,
  last_seen_at TEXT
);

CREATE TABLE IF NOT EXISTS link_codes(
  code_hash TEXT PRIMARY KEY,                               -- SHA-256 of the one-time code; the code itself is shown once and never stored
  assistant_id TEXT NOT NULL REFERENCES assistants(id),
  scopes TEXT NOT NULL,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT
);

CREATE TABLE IF NOT EXISTS assistant_tokens(
  id TEXT PRIMARY KEY,
  assistant_id TEXT NOT NULL REFERENCES assistants(id),
  kind TEXT NOT NULL CHECK(kind IN ('access','refresh')),
  token_hash TEXT NOT NULL UNIQUE,                          -- SHA-256 of the token; the token itself is never stored
  scopes TEXT NOT NULL,
  family TEXT NOT NULL,                                     -- every token handed out from one registration shares a family
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS ext_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,                     -- the cursor an assistant resumes from after it reconnects
  assistant_id TEXT NOT NULL REFERENCES assistants(id),
  at TEXT NOT NULL,
  type TEXT NOT NULL,
  request_id TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ext_events_by_assistant ON ext_events(assistant_id, id);

CREATE TABLE IF NOT EXISTS ext_audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  assistant_id TEXT NOT NULL REFERENCES assistants(id),
  owner_id TEXT NOT NULL,
  actor TEXT NOT NULL,                                      -- the responsible identity: a person id, an assistant id, or system
  kind TEXT NOT NULL,
  request_id TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL,
  explanation TEXT NOT NULL DEFAULT '',                     -- a concise reason for the decision
  permission TEXT NOT NULL DEFAULT '',                      -- the scope or capability that was exercised
  sources TEXT NOT NULL DEFAULT '[]',                       -- JSON list of the information sources used
  detail TEXT NOT NULL DEFAULT '{{}}'
);
CREATE INDEX IF NOT EXISTS ext_audit_by_assistant ON ext_audit(assistant_id, id);

CREATE TABLE IF NOT EXISTS tickets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,                     -- shown as SUP-0001
  source TEXT NOT NULL CHECK(source IN ('email','api')),
  category TEXT NOT NULL,
  subject TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  priority TEXT NOT NULL DEFAULT 'normal',
  requester TEXT NOT NULL DEFAULT '',                       -- an email address, or the assistant's account reference
  assistant_id TEXT REFERENCES assistants(id),
  thread_key TEXT NOT NULL DEFAULT '',                      -- the mail provider's thread id
  feature_stage TEXT,                                       -- policy.FEATURE_STAGES, only for a feature request
  analysis TEXT NOT NULL DEFAULT '{{}}',
  unread INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tickets_by_thread ON tickets(thread_key);

CREATE TABLE IF NOT EXISTS ticket_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id INTEGER NOT NULL REFERENCES tickets(id),
  direction TEXT NOT NULL CHECK(direction IN ('in','out','note')),
  channel TEXT NOT NULL CHECK(channel IN ('email','api','internal')),
  message_id TEXT NOT NULL UNIQUE,                          -- the email Message-ID, or api:<assistant>:<request id>. The same one is never stored twice.
  in_reply_to TEXT NOT NULL DEFAULT '',
  sender TEXT NOT NULL DEFAULT '',
  recipient TEXT NOT NULL DEFAULT '',
  subject TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL,                                       -- untrusted text from outside. It is only ever shown, never obeyed.
  at TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'received' CHECK(state IN ('received','draft','approved','sending','sent','failed','discarded')),
  approval_id INTEGER REFERENCES approvals(id),
  approved_by TEXT,
  sent_at TEXT,
  claimed_at TEXT,                                          -- when a send began. Only one send of a reply can begin at a time.
  error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ticket_messages_by_ticket ON ticket_messages(ticket_id, id);

CREATE TABLE IF NOT EXISTS meetings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,                     -- shown as MTG-0001
  call_id INTEGER NOT NULL UNIQUE REFERENCES calls(id),
  channel_id TEXT NOT NULL REFERENCES channels(id),         -- the Board Room, direct message or group chat the meeting belongs to
  title TEXT NOT NULL DEFAULT '',
  started_by TEXT NOT NULL REFERENCES people(id),
  started_at TEXT NOT NULL,
  ended_at TEXT,
  retention_days INTEGER NOT NULL,                          -- how long the transcript is kept after the meeting ends
  purged_at TEXT,                                           -- when the transcript was removed under that rule
  summary_state TEXT NOT NULL DEFAULT 'none' CHECK(summary_state IN ('none','draft','final')),
  summary TEXT NOT NULL DEFAULT '{{}}',                       -- the notes as finalized by a person
  summary_by TEXT REFERENCES people(id),
  summary_at TEXT
);
CREATE INDEX IF NOT EXISTS meetings_by_channel ON meetings(channel_id, id);

CREATE TABLE IF NOT EXISTS meeting_consent(
  meeting_id INTEGER NOT NULL REFERENCES meetings(id),
  person_id TEXT NOT NULL REFERENCES people(id),
  transcript INTEGER NOT NULL,                              -- 1: agrees to a written transcript. Audio is never recorded.
  at TEXT NOT NULL,
  PRIMARY KEY(meeting_id, person_id)
);

CREATE TABLE IF NOT EXISTS transcript_segments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id),
  person_id TEXT NOT NULL REFERENCES people(id),
  at TEXT NOT NULL,
  text TEXT NOT NULL,
  source TEXT NOT NULL CHECK(source IN ('speech','typed','agent')),
  turn INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS transcript_by_meeting ON transcript_segments(meeting_id, id);

CREATE TABLE IF NOT EXISTS meeting_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id),
  kind TEXT NOT NULL CHECK(kind IN ('decision','action','question','task')),
  text TEXT NOT NULL,
  owner_id TEXT REFERENCES people(id),
  proposed_by TEXT NOT NULL REFERENCES people(id),
  state TEXT NOT NULL DEFAULT 'proposed' CHECK(state IN ('proposed','confirmed','rejected')),   -- a suggestion is only ever a proposal until a person confirms it
  task_id INTEGER REFERENCES tasks(id),
  created_at TEXT NOT NULL,
  reviewed_by TEXT REFERENCES people(id),
  reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS meeting_metrics(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id),
  at TEXT NOT NULL,
  kind TEXT NOT NULL,                                       -- response_latency_ms | recognition_ms | synthesis_ms | model_tokens | voice_seconds
  value REAL NOT NULL,
  person_id TEXT,
  detail TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS usage(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  person_id TEXT NOT NULL REFERENCES people(id),            -- the agent that did the work
  model_id TEXT NOT NULL,                                   -- the model it ran on at the time
  kind TEXT NOT NULL DEFAULT 'message',                     -- what the work was for: message | call | task
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS usage_by_time ON usage(at);

CREATE TABLE IF NOT EXISTS calls(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel_id TEXT NOT NULL REFERENCES channels(id),         -- the room the call was started from
  chat_id TEXT REFERENCES channels(id),                     -- the chat room made for this call (call:<id>); kept after the call
  started_by TEXT NOT NULL REFERENCES people(id),
  started_at TEXT NOT NULL,
  ended_at TEXT,
  end_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS calls_by_channel ON calls(channel_id, id);

CREATE TABLE IF NOT EXISTS call_participants(
  call_id INTEGER NOT NULL REFERENCES calls(id),
  person_id TEXT NOT NULL REFERENCES people(id),
  state TEXT NOT NULL CHECK(state IN ('invited','joined','left','declined','removed')),
  invited_by TEXT NOT NULL DEFAULT '',
  joined_at TEXT,
  left_at TEXT,
  seen_at TEXT,                                             -- a person in a call checks in every few seconds
  muted INTEGER NOT NULL DEFAULT 0,                         -- 1: this person has muted their microphone
  PRIMARY KEY(call_id, person_id)
);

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
  consumed_at TEXT,                                         -- set once when an approved action is carried out. It can only happen once.
  approval_class TEXT NOT NULL DEFAULT 'operational',       -- operational | feature_development | production_release
  ticket_id INTEGER                                         -- the support ticket this approval belongs to, if any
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
CREATE TRIGGER IF NOT EXISTS ext_audit_no_update BEFORE UPDATE ON ext_audit
BEGIN SELECT RAISE(ABORT, 'The assistant audit log can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS ext_audit_no_delete BEFORE DELETE ON ext_audit
BEGIN SELECT RAISE(ABORT, 'The assistant audit log can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS decision_log_no_update BEFORE UPDATE ON decision_log
BEGIN SELECT RAISE(ABORT, 'The decision log can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS decision_log_no_delete BEFORE DELETE ON decision_log
BEGIN SELECT RAISE(ABORT, 'The decision log can only be added to.'); END;
"""
