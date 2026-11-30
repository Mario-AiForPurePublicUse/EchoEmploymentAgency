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

ACK_COLUMNS = """
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id INTEGER NOT NULL UNIQUE REFERENCES tickets(id),   -- one acknowledgment per ticket, ever
  product_id TEXT NOT NULL REFERENCES products(id),
  to_address TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'prepared' CHECK(state IN ('prepared','queued','attempted','sent','failed','uncertain','delivered')),   -- sent: the provider accepted it. uncertain: it may or may not have gone out
  mode TEXT NOT NULL DEFAULT 'simulated' CHECK(mode IN ('simulated','live')),
  attempts INTEGER NOT NULL DEFAULT 0,
  error_stage TEXT NOT NULL DEFAULT '',
  error_code TEXT NOT NULL DEFAULT '',
  error_detail TEXT NOT NULL DEFAULT '',
  provider_id TEXT NOT NULL DEFAULT '',
  claimed_at TEXT,                                          -- when a live send began. Only one send of an acknowledgment can begin.
  created_at TEXT NOT NULL,
  sent_at TEXT
"""

_ROLES = ", ".join(f"'{r}'" for r in policy.ROLE_LABEL)
USER_COLUMNS = f"""
  login TEXT PRIMARY KEY,                -- what is typed to sign in, in lower case
  person_id TEXT NOT NULL UNIQUE REFERENCES people(id),
  role TEXT NOT NULL CHECK(role IN ({_ROLES})),   -- the account permission. Separate from rank.
  password_hash TEXT NOT NULL DEFAULT '',                   -- empty until the launcher's set-password command sets one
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

-- ===== version 4 =====================================================================================================
CREATE TABLE IF NOT EXISTS employees(
  person_id TEXT PRIMARY KEY REFERENCES people(id),
  uid TEXT NOT NULL UNIQUE,                                 -- permanent identifier, EMP-xxxxxxxx. Never reused and never tied to a model, voice or device.
  department TEXT NOT NULL DEFAULT '',
  lifecycle TEXT NOT NULL DEFAULT 'draft' CHECK(lifecycle IN ('draft','awaiting_qualification','awaiting_approval','approved','active','paused','maintenance','suspended','retired')),
  personality TEXT NOT NULL DEFAULT '',
  communication TEXT NOT NULL DEFAULT '{{}}',                 -- JSON: how they like to be addressed and how they write
  aliases TEXT NOT NULL DEFAULT '[]',                       -- JSON: other names and titles people may use for them
  provider TEXT NOT NULL DEFAULT '',                        -- a policy.PROVIDER_KINDS key
  harness_version INTEGER NOT NULL DEFAULT 0,               -- the harness_versions row in use; 0 means none yet
  tools TEXT NOT NULL DEFAULT '[]',                         -- JSON: the approved tools. Anything not listed is refused.
  knowledge_scopes TEXT NOT NULL DEFAULT '[]',              -- JSON: shared knowledge it may read, such as "shared" or "product:ainanban"
  resources TEXT NOT NULL DEFAULT '[]',                     -- JSON: the computing resources it may run on
  privacy TEXT NOT NULL DEFAULT 'any' CHECK(privacy IN ('any','local_only')),
  can_delegate INTEGER NOT NULL DEFAULT 0,
  daily_token_limit INTEGER,                                -- empty: no limit set
  monthly_spend_cents INTEGER,
  qualification TEXT NOT NULL DEFAULT '{{}}',                 -- JSON: the tests required, and each result with who recorded it and when
  config_version INTEGER NOT NULL DEFAULT 1,
  created_by TEXT NOT NULL DEFAULT 'system',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  activated_at TEXT,
  activated_by TEXT,
  retired_at TEXT
);

CREATE TABLE IF NOT EXISTS employee_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id TEXT NOT NULL REFERENCES people(id),
  version INTEGER NOT NULL,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  change TEXT NOT NULL,
  before TEXT NOT NULL DEFAULT '{{}}',
  after TEXT NOT NULL DEFAULT '{{}}'
);
CREATE INDEX IF NOT EXISTS employee_history_by_person ON employee_history(person_id, id);

-- The face of an AI employee (the Face Engine). One row per employee, made once and kept: nothing here is regenerated by a sign-in, a model or voice change, a restart, a pause or a promotion.
-- A replacement is a person's decision, approved, and the face it replaces is kept in visual_history.
CREATE TABLE IF NOT EXISTS visual_identities(
  person_id TEXT PRIMARY KEY REFERENCES people(id),
  status TEXT NOT NULL CHECK(status IN ('proposed','approved')),   -- proposed: shown only to the administrator; the employee's existing picture stays in use until a person approves
  revision INTEGER NOT NULL DEFAULT 1,                      -- 1 when made, one more for each approved replacement
  seed TEXT NOT NULL,                                       -- the exact text the generator was given, so the same face can be made again
  nonce INTEGER NOT NULL,                                   -- which attempt of that seed was valid and distinguishable
  generator_revision TEXT NOT NULL,
  face_engine TEXT NOT NULL,                                -- the Face Engine version that made it
  contract INTEGER NOT NULL,                                -- the Open Bot Avatar definition contract the definition was checked against
  definition TEXT NOT NULL,                                 -- JSON: exactly the definition the renderer is given (a silhouette and eyes, nothing else)
  family TEXT NOT NULL,
  body_color TEXT NOT NULL,
  color_name TEXT NOT NULL,
  eye_color TEXT NOT NULL,
  material TEXT NOT NULL CHECK(material IN ('flat','glass','fluffy')),
  depth INTEGER NOT NULL,
  signature TEXT NOT NULL UNIQUE,                           -- what makes two faces different; two employees never share one
  portrait TEXT NOT NULL,                                   -- the neutral portrait (SVG), drawn by Echo from the definition
  integrity TEXT NOT NULL,                                  -- a fingerprint of the definition, colours, depth, material and portrait
  created_at TEXT NOT NULL,
  approved_at TEXT,
  approved_by TEXT
);
CREATE TABLE IF NOT EXISTS visual_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id TEXT NOT NULL REFERENCES people(id),
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  event TEXT NOT NULL,                                      -- created, approved, replaced, material_changed, repaired
  revision INTEGER NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  before TEXT NOT NULL DEFAULT '{{}}',                        -- JSON: the face this event replaced, enough to show or restore it
  integrity TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS visual_history_by_person ON visual_history(person_id, id);
CREATE TRIGGER IF NOT EXISTS visual_history_no_update BEFORE UPDATE ON visual_history
BEGIN SELECT RAISE(ABORT, 'The appearance history can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS visual_history_no_delete BEFORE DELETE ON visual_history
BEGIN SELECT RAISE(ABORT, 'The appearance history can only be added to.'); END;
-- How an employee's face is shown. These change what is drawn and how much it costs, never which face it is.
CREATE TABLE IF NOT EXISTS visual_prefs(
  person_id TEXT PRIMARY KEY REFERENCES people(id),
  provider TEXT NOT NULL DEFAULT 'open-bot-avatar' CHECK(provider IN ('open-bot-avatar','static-portrait','disabled')),
  video TEXT NOT NULL DEFAULT 'auto' CHECK(video IN ('auto','on','off')),
  quality TEXT NOT NULL DEFAULT 'automatic' CHECK(quality IN ('automatic','standard','enhanced','power-efficient','static')),
  reduced_motion TEXT NOT NULL DEFAULT 'system' CHECK(reduced_motion IN ('system','on','off')),
  auto_resource INTEGER NOT NULL DEFAULT 1,                 -- the engine may lower quality when the computer is busy
  updated_at TEXT NOT NULL,
  updated_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS harness_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id TEXT NOT NULL REFERENCES people(id),
  version INTEGER NOT NULL,
  schema_version INTEGER NOT NULL,
  config TEXT NOT NULL,                                     -- JSON, validated by harness_service
  instructions TEXT NOT NULL DEFAULT '',                    -- readable Markdown
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(person_id, version)
);

CREATE TABLE IF NOT EXISTS storage_mappings(
  id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'models',
  location TEXT NOT NULL,                                   -- where it is on its own device, as the owner reported it. Never opened by Echo.
  resource_id TEXT,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_registry(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  family TEXT NOT NULL DEFAULT '',
  version TEXT NOT NULL DEFAULT '',
  provenance TEXT NOT NULL DEFAULT '',
  storage_id TEXT REFERENCES storage_mappings(id),
  path TEXT NOT NULL DEFAULT '',                            -- relative to the storage mapping
  format TEXT NOT NULL DEFAULT '',
  quantization TEXT NOT NULL DEFAULT '',
  size_bytes INTEGER,
  sha256 TEXT NOT NULL DEFAULT '',
  verified_at TEXT,
  licence TEXT NOT NULL DEFAULT '',
  modalities TEXT NOT NULL DEFAULT '[]',
  runtimes TEXT NOT NULL DEFAULT '[]',
  memory_mb INTEGER,
  context_tokens INTEGER,
  state TEXT NOT NULL DEFAULT 'discovered' CHECK(state IN ('discovered','quarantined','verified','approved','available','retired')),
  state_reason TEXT NOT NULL DEFAULT '',
  qualification TEXT NOT NULL DEFAULT 'not_run',
  performance TEXT NOT NULL DEFAULT '{{}}',                   -- measured numbers only, each with who measured it and when
  source TEXT NOT NULL DEFAULT 'manual',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resources(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  os TEXT NOT NULL DEFAULT '',
  arch TEXT NOT NULL DEFAULT '',
  ram_mb INTEGER,
  gpu TEXT NOT NULL DEFAULT '[]',
  storage_gb INTEGER,
  runtimes TEXT NOT NULL DEFAULT '[]',                      -- what it reports it can run. A storage-only device lists none.
  connectivity TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'proposed' CHECK(state IN ('proposed','approved','revoked')),
  concurrency INTEGER NOT NULL DEFAULT 1,
  reserve_interactive INTEGER NOT NULL DEFAULT 0,           -- slots kept free for voice and text
  constraints TEXT NOT NULL DEFAULT '{{}}',                   -- thermal and power limits
  availability TEXT NOT NULL DEFAULT '{{}}',
  last_heartbeat TEXT,
  load INTEGER NOT NULL DEFAULT 0,
  intermittent INTEGER NOT NULL DEFAULT 0,
  simulated INTEGER NOT NULL DEFAULT 0,
  created_by TEXT NOT NULL DEFAULT 'system',
  created_at TEXT NOT NULL,
  approved_by TEXT,
  approved_at TEXT,
  revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS resource_models(
  resource_id TEXT NOT NULL REFERENCES resources(id),
  model_id TEXT NOT NULL REFERENCES model_registry(id),
  runtime TEXT NOT NULL DEFAULT '',
  loaded INTEGER NOT NULL DEFAULT 0,
  reported_at TEXT NOT NULL,
  PRIMARY KEY(resource_id, model_id)
);

CREATE TABLE IF NOT EXISTS device_invites(
  code_hash TEXT PRIMARY KEY,                               -- SHA-256 of the pairing code. The code is shown once and never stored.
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  resource_id TEXT REFERENCES resources(id),
  claim_hash TEXT NOT NULL DEFAULT '',                      -- SHA-256 of the secret the device keeps to collect its credential after approval
  claimed_at TEXT
);

CREATE TABLE IF NOT EXISTS device_credentials(
  id TEXT PRIMARY KEY,
  resource_id TEXT NOT NULL REFERENCES resources(id),
  token_hash TEXT NOT NULL UNIQUE,
  scopes TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  employee_id TEXT NOT NULL REFERENCES people(id),
  channel TEXT NOT NULL CHECK(channel IN ('voice','text','execution')),
  kind TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  payload TEXT NOT NULL DEFAULT '{{}}',
  state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','running','awaiting_approval','succeeded','failed','cancelled','dead','uncertain')),
  workload INTEGER NOT NULL DEFAULT 4 CHECK(workload BETWEEN 1 AND 5),
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  lease_token TEXT,                                         -- whoever holds the lease must show this to finish the job
  lease_owner TEXT,
  lease_expires_at TEXT,
  heartbeat_at TEXT,
  checkpoint TEXT NOT NULL DEFAULT '{{}}',
  correlation_id TEXT NOT NULL,
  parent_job_id INTEGER REFERENCES jobs(id),
  delegation_id INTEGER,
  depth INTEGER NOT NULL DEFAULT 0,
  idempotency_key TEXT UNIQUE,
  approval_id INTEGER REFERENCES approvals(id),
  resource_id TEXT REFERENCES resources(id),
  model_id TEXT,
  external_effect INTEGER NOT NULL DEFAULT 0,               -- 1: running it may change something outside Echo, so an uncertain outcome must be reconciled before a retry
  deadline TEXT,
  not_before TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  result TEXT,
  error_stage TEXT NOT NULL DEFAULT '',
  error_code TEXT NOT NULL DEFAULT '',
  error_detail TEXT NOT NULL DEFAULT '',
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  task_id INTEGER REFERENCES tasks(id),
  product_id TEXT,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(state, workload, id);
CREATE INDEX IF NOT EXISTS jobs_by_employee ON jobs(employee_id, state);

CREATE TABLE IF NOT EXISTS job_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER NOT NULL REFERENCES jobs(id),
  at TEXT NOT NULL,
  kind TEXT NOT NULL,
  data TEXT NOT NULL DEFAULT '{{}}',
  correlation_id TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS job_events_by_job ON job_events(job_id, id);

CREATE TABLE IF NOT EXISTS employee_channels(
  person_id TEXT NOT NULL REFERENCES people(id),
  channel TEXT NOT NULL CHECK(channel IN ('voice','text','execution')),
  muted INTEGER NOT NULL DEFAULT 0,                         -- voice: no audio from this employee
  paused INTEGER NOT NULL DEFAULT 0,                        -- execution: no new work is claimed
  stopped INTEGER NOT NULL DEFAULT 0,                       -- the emergency stop for this employee
  note TEXT NOT NULL DEFAULT '',
  version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(person_id, channel)
);

CREATE TABLE IF NOT EXISTS delegations(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  requested_by TEXT NOT NULL REFERENCES people(id),
  assigned_to TEXT NOT NULL REFERENCES people(id),
  objective TEXT NOT NULL,
  parent_task_id INTEGER REFERENCES tasks(id),
  parent_delegation_id INTEGER REFERENCES delegations(id),
  root_id INTEGER,
  depth INTEGER NOT NULL DEFAULT 0,
  product_id TEXT,
  correlation_id TEXT NOT NULL,
  tools TEXT NOT NULL DEFAULT '[]',
  data_scope TEXT NOT NULL DEFAULT '[]',
  priority TEXT NOT NULL DEFAULT 'normal',
  deadline TEXT,
  deliverable TEXT NOT NULL DEFAULT '',
  verification TEXT NOT NULL DEFAULT '',
  budget_tokens INTEGER,
  approval_status TEXT NOT NULL DEFAULT 'not_required' CHECK(approval_status IN ('not_required','pending','approved','declined')),
  approval_id INTEGER REFERENCES approvals(id),
  state TEXT NOT NULL DEFAULT 'proposed' CHECK(state IN ('proposed','queued','done','failed','cancelled')),
  job_id INTEGER REFERENCES jobs(id),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS push_subscriptions(
  id TEXT PRIMARY KEY,
  person_id TEXT NOT NULL REFERENCES people(id),
  endpoint TEXT NOT NULL UNIQUE,                            -- where a browser's push service takes a message for this device
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  user_agent TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS routing_context(
  conversation_id TEXT NOT NULL,
  speaker TEXT NOT NULL,                                    -- each person keeps their own: one person changing who they talk to does not change it for another
  addressee TEXT,
  turn INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(conversation_id, speaker)
);

CREATE TABLE IF NOT EXISTS conversation_permissions(
  conversation_id TEXT NOT NULL,
  person_id TEXT NOT NULL REFERENCES people(id),
  hear INTEGER NOT NULL DEFAULT 1,
  context INTEGER NOT NULL DEFAULT 1,
  speak INTEGER NOT NULL DEFAULT 1,
  act INTEGER NOT NULL DEFAULT 0,
  revoked_at TEXT,
  PRIMARY KEY(conversation_id, person_id)
);

CREATE TABLE IF NOT EXISTS objectives(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','achieved','dropped')),
  owner_id TEXT REFERENCES people(id),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  objective_id INTEGER REFERENCES objectives(id),
  product_id TEXT REFERENCES products(id),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','on_hold','done','dropped')),
  owner_id TEXT REFERENCES people(id),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS milestones(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  project_id INTEGER REFERENCES projects(id),
  product_id TEXT REFERENCES products(id),
  due_at TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','done','dropped')),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_dependencies(
  task_id INTEGER NOT NULL REFERENCES tasks(id),
  depends_on INTEGER NOT NULL REFERENCES tasks(id),
  PRIMARY KEY(task_id, depends_on)
);

CREATE TABLE IF NOT EXISTS task_evidence(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL REFERENCES tasks(id),
  kind TEXT NOT NULL,                                       -- test_result | link | note | file | log
  text TEXT NOT NULL,
  added_by TEXT NOT NULL,
  verified_by TEXT,
  verified_at TEXT,
  at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products(
  id TEXT PRIMARY KEY,                                      -- permanent, for example ainanban
  name TEXT NOT NULL,
  icon TEXT NOT NULL DEFAULT '',                            -- a small image as a data URL, or empty
  color TEXT NOT NULL DEFAULT '#0E3A36',
  description TEXT NOT NULL DEFAULT '',
  platform TEXT NOT NULL DEFAULT 'cross_platform',
  status TEXT NOT NULL DEFAULT 'in_development',
  owner_id TEXT REFERENCES people(id),
  repository TEXT NOT NULL DEFAULT '{{}}',                    -- JSON: url, branch, notes. Nothing is fetched from it.
  settings TEXT NOT NULL DEFAULT '{{}}',                      -- JSON: monitoring, notifications, acknowledgments
  support_address TEXT NOT NULL DEFAULT '',
  auto_ack INTEGER NOT NULL DEFAULT 0,                      -- 1 only after the owner approved live automatic acknowledgments
  created_at TEXT NOT NULL,
  archived_at TEXT
);

CREATE TABLE IF NOT EXISTS product_members(
  product_id TEXT NOT NULL REFERENCES products(id),
  person_id TEXT NOT NULL REFERENCES people(id),
  responsibility TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(product_id, person_id)
);

CREATE TABLE IF NOT EXISTS product_releases(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id TEXT NOT NULL REFERENCES products(id),
  version TEXT NOT NULL,
  build TEXT NOT NULL DEFAULT '',
  released_on TEXT,
  notes TEXT NOT NULL DEFAULT '',
  test_status TEXT NOT NULL DEFAULT 'unknown',
  distribution TEXT NOT NULL DEFAULT 'not_distributed',
  evidence TEXT NOT NULL DEFAULT '',                        -- what shows it reached users: a store page, a build number from the store, a screenshot note
  approval_id INTEGER REFERENCES approvals(id),
  limitations TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'manual',
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(product_id, version, build)
);

CREATE TABLE IF NOT EXISTS product_status(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id TEXT NOT NULL REFERENCES products(id),
  kind TEXT NOT NULL,
  value TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'manual',
  origin TEXT NOT NULL DEFAULT '',                          -- who or what reported it: a person, a document, an integration name
  checked_at TEXT NOT NULL,
  verification TEXT NOT NULL DEFAULT 'unverified',
  version TEXT NOT NULL DEFAULT '',
  owner_id TEXT REFERENCES people(id),
  connection TEXT NOT NULL DEFAULT 'not_connected'
);
CREATE INDEX IF NOT EXISTS product_status_by_product ON product_status(product_id, kind, id);

CREATE TABLE IF NOT EXISTS product_audits(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id TEXT NOT NULL REFERENCES products(id),
  title TEXT NOT NULL,
  severity TEXT NOT NULL DEFAULT 'medium' CHECK(severity IN ('low','medium','high','critical')),
  state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','accepted','resolved')),
  detail TEXT NOT NULL DEFAULT '',
  evidence TEXT NOT NULL DEFAULT '',                        -- required before a finding can be marked resolved
  source TEXT NOT NULL DEFAULT 'manual',
  document TEXT NOT NULL DEFAULT '',
  reviewed INTEGER NOT NULL DEFAULT 0,                      -- 1: the owner reviewed an imported finding and attached it to this product
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS product_routes(
  address TEXT PRIMARY KEY,                                 -- a mailbox address, lower case
  product_id TEXT NOT NULL REFERENCES products(id)
);

CREATE TABLE IF NOT EXISTS ack_templates(
  product_id TEXT NOT NULL REFERENCES products(id),
  category TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY(product_id, category)
);

CREATE TABLE IF NOT EXISTS acknowledgments({ACK_COLUMNS});

CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id TEXT NOT NULL REFERENCES people(id),
  kind TEXT NOT NULL,
  urgency TEXT NOT NULL DEFAULT 'normal',
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  subject_type TEXT NOT NULL DEFAULT '',
  subject_id TEXT NOT NULL DEFAULT '',
  product_id TEXT,
  dedupe_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  read_at TEXT,
  UNIQUE(person_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS notifications_by_person ON notifications(person_id, id);

CREATE TABLE IF NOT EXISTS notification_prefs(
  person_id TEXT NOT NULL REFERENCES people(id),
  product_id TEXT NOT NULL DEFAULT '',                      -- empty: applies everywhere
  muted_kinds TEXT NOT NULL DEFAULT '[]',
  min_urgency TEXT NOT NULL DEFAULT 'low',
  quiet_start TEXT NOT NULL DEFAULT '',                     -- HH:MM in UTC; empty: no quiet hours
  quiet_end TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(person_id, product_id)
);

CREATE TRIGGER IF NOT EXISTS employee_history_no_update BEFORE UPDATE ON employee_history
BEGIN SELECT RAISE(ABORT, 'The employee configuration history can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS employee_history_no_delete BEFORE DELETE ON employee_history
BEGIN SELECT RAISE(ABORT, 'The employee configuration history can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS job_events_no_update BEFORE UPDATE ON job_events
BEGIN SELECT RAISE(ABORT, 'Job events can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS job_events_no_delete BEFORE DELETE ON job_events
BEGIN SELECT RAISE(ABORT, 'Job events can only be added to.'); END;
CREATE TRIGGER IF NOT EXISTS harness_versions_no_update BEFORE UPDATE ON harness_versions
BEGIN SELECT RAISE(ABORT, 'A harness version never changes. Save a new version instead.'); END;

-- ===== version 5 =====================================================================================================
CREATE TABLE IF NOT EXISTS pricing(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  unit TEXT NOT NULL DEFAULT 'per_million_tokens',
  currency TEXT NOT NULL,
  input_micro INTEGER NOT NULL,                             -- price of one million input tokens, in millionths of the currency unit
  output_micro INTEGER NOT NULL,
  cached_input_micro INTEGER NOT NULL DEFAULT 0,
  tool_micro INTEGER NOT NULL DEFAULT 0,                    -- a flat charge per tool call, where the provider bills one
  effective_from TEXT NOT NULL,
  source TEXT NOT NULL,                                     -- where the price was read: a URL, a document, a person
  verified_at TEXT,                                         -- when a person last checked it against that source
  approved_by TEXT,                                         -- a price counts only once a person approved it
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pricing_by_model ON pricing(provider, model, effective_from);

CREATE TABLE IF NOT EXISTS budgets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scope TEXT NOT NULL CHECK(scope IN ('employee','task','product','organization')),
  scope_id TEXT NOT NULL DEFAULT '',
  currency TEXT NOT NULL,
  limit_micro INTEGER NOT NULL CHECK(limit_micro >= 0),
  period TEXT NOT NULL DEFAULT 'total' CHECK(period IN ('total','day','month')),
  active INTEGER NOT NULL DEFAULT 1,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budget_reservations(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER REFERENCES jobs(id),
  employee_id TEXT REFERENCES people(id),
  product_id TEXT,
  task_id INTEGER,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  currency TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'reserved' CHECK(state IN ('reserved','settled','released')),
  cost_kind TEXT NOT NULL DEFAULT 'reserved' CHECK(cost_kind IN ('estimated','reserved','reported','invoiced')),
  reserved_micro INTEGER NOT NULL,
  settled_micro INTEGER,
  budget_ids TEXT NOT NULL DEFAULT '[]',
  pricing_id INTEGER REFERENCES pricing(id),
  created_at TEXT NOT NULL,
  settled_at TEXT,
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS reservations_by_state ON budget_reservations(state);

CREATE TABLE IF NOT EXISTS attachments(
  id TEXT PRIMARY KEY,                                      -- random, the only name the file has on disk
  ticket_id INTEGER NOT NULL REFERENCES tickets(id),
  product_id TEXT REFERENCES products(id),
  original_name TEXT NOT NULL,                              -- what the sender called it. Shown as text, never used as a path.
  safe_name TEXT NOT NULL,
  declared_type TEXT NOT NULL DEFAULT '',
  detected_type TEXT NOT NULL DEFAULT '',
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'quarantined' CHECK(state IN ('quarantined','clean','rejected','deleted')),
  reason TEXT NOT NULL DEFAULT '',
  scanner TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  scanned_at TEXT,
  expires_at TEXT,
  deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS repo_sources(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id TEXT NOT NULL REFERENCES products(id),
  owner_repo TEXT NOT NULL,                                 -- owner/name on GitHub
  branch TEXT NOT NULL DEFAULT 'main',
  enabled INTEGER NOT NULL DEFAULT 1,
  last_attempt_at TEXT,
  last_success_at TEXT,
  last_revision TEXT NOT NULL DEFAULT '',
  last_error TEXT NOT NULL DEFAULT '',
  rate_limit_until TEXT,
  UNIQUE(product_id, owner_repo)
);

CREATE TABLE IF NOT EXISTS repo_imports(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id TEXT NOT NULL REFERENCES products(id),
  source_id INTEGER REFERENCES repo_sources(id),
  kind TEXT NOT NULL,                                       -- releases | changelog | audit | roadmap | testing
  document TEXT NOT NULL,
  revision TEXT NOT NULL,                                   -- the exact commit the text was read at
  fetched_at TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending_review' CHECK(state IN ('pending_review','accepted','rejected','invalid')),
  parsed TEXT NOT NULL DEFAULT '{{}}',
  changes TEXT NOT NULL DEFAULT '[]',
  problem TEXT NOT NULL DEFAULT '',
  reviewed_by TEXT,
  reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS sandbox_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  employee_id TEXT,
  job_id INTEGER,
  provider TEXT NOT NULL,
  command TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'running',
  exit_code INTEGER,
  limits TEXT NOT NULL DEFAULT '{{}}',
  violations TEXT NOT NULL DEFAULT '[]',
  output_bytes INTEGER NOT NULL DEFAULT 0,
  started_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS media_grants(
  id TEXT PRIMARY KEY,
  call_id INTEGER NOT NULL REFERENCES calls(id),
  person_id TEXT NOT NULL REFERENCES people(id),
  generation INTEGER NOT NULL,
  can_publish INTEGER NOT NULL,
  issued_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS media_grants_by_call ON media_grants(call_id, person_id);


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


# Columns added to tables that already exist in a version 3 database. Applied on every start: a column already there is skipped,
# so a new database and an upgraded one end up identical.
V4_COLUMNS = {
    "tickets": [("product_id", "TEXT REFERENCES products(id)"), ("assigned_to", "TEXT REFERENCES people(id)"), ("app_version", "TEXT NOT NULL DEFAULT ''"), ("release_id", "INTEGER")],
    "tasks": [("product_id", "TEXT REFERENCES products(id)"), ("project_id", "INTEGER REFERENCES projects(id)"), ("milestone_id", "INTEGER REFERENCES milestones(id)"),
              ("objective_id", "INTEGER REFERENCES objectives(id)"), ("due_at", "TEXT"), ("acceptance", "TEXT NOT NULL DEFAULT ''")],
    "memory": [("product_id", "TEXT REFERENCES products(id)"), ("category", "TEXT NOT NULL DEFAULT 'general'"), ("title", "TEXT NOT NULL DEFAULT ''"),
               ("verification", "TEXT NOT NULL DEFAULT 'unverified'"), ("review", "TEXT NOT NULL DEFAULT 'approved'"), ("version", "INTEGER NOT NULL DEFAULT 1"),
               ("superseded_by", "INTEGER"), ("provenance", "TEXT NOT NULL DEFAULT '{}'"), ("reviewed_by", "TEXT"), ("reviewed_at", "TEXT"), ("retain_until", "TEXT")],
    "approvals": [("binding", "TEXT NOT NULL DEFAULT ''"), ("expires_at", "TEXT")],
}
V4_COLUMNS["call_participants"] = [("moderated", "INTEGER NOT NULL DEFAULT 0")]            # muted by a moderator: the person cannot unmute themselves
V4_COLUMNS["approvals"] += [("permission_version", "INTEGER"), ("revoked_at", "TEXT"), ("revoked_by", "TEXT")]      # the requester's permissions when asked; and a person withdrawing it before it is used
V4_COLUMNS["ticket_messages"] = [("drafted_by", "TEXT NOT NULL DEFAULT ''")]                  # who wrote an outgoing draft: a person, or an AI employee that was allowed to
V4_COLUMNS["tickets"] += [("review_reason", "TEXT NOT NULL DEFAULT ''")]                  # why a message that claimed to continue a ticket was held for a person instead
V4_COLUMNS["resources"] = [("work_kinds", """TEXT NOT NULL DEFAULT '["inference"]'""")]      # the kinds of job this device may claim: nothing else, whatever is queued
V4_COLUMNS["device_credentials"] = [("suspended_at", "TEXT")]                               # set by the emergency stop: the device may report in but takes and reports no work
V4_COLUMNS["users"] = [("suspended_at", "TEXT")]                                             # a suspended account cannot sign in and its sessions stop working at once
