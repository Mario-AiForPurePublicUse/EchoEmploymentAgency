# Permanent visual identity

`backend/app/services/face_service.py`, tables `visual_identities`, `visual_history`, `visual_prefs` (`backend/app/db/models.py`).

## What is stored, once per employee

`visual_identities`, one row per employee (`person_id` is the key and points at the employee's permanent `EMP-` identifier through `employees`):

| Column | Meaning |
| --- | --- |
| `status` | `proposed` (an employee that already existed; the administrator sees it, everyone else sees the picture the employee already has) or `approved` (shown everywhere) |
| `revision` | 1 when made, plus one for each approved replacement |
| `seed`, `nonce`, `generator_revision` | exactly what the generator was given and which attempt was used |
| `face_engine`, `contract` | the Face Engine version that made it; the renderer's definition contract it satisfies (1) |
| `definition` | the complete definition as JSON: the visual identity identifier (`id`, `echo-face-` plus ten hex digits), `name`, `body.path`, `eyes` |
| `family`, `body_color`, `color_name`, `eye_color`, `material`, `depth` | how it is dressed; the material is the canonical one (`flat` when made) |
| `signature` | what makes it different from every other employee's face; `UNIQUE` |
| `portrait` | the neutral portrait (SVG), drawn by Echo from the definition |
| `integrity` | SHA-256 over the definition, both colours, depth, material and portrait |
| `created_at`, `approved_at`, `approved_by` | timestamps and the person who approved |

`visual_history` is append-only (the database refuses an update or a delete): created, approved, replaced, material changed, repaired, each with who, when, why, the integrity fingerprint, and, for a replacement or a material change, **the face it replaced**, enough to show or restore it. `visual_prefs` holds how it is shown (below) and may change freely.

The full definition and the portrait are stored, not only the seed, so a later generator never changes a face that exists.

## When a face is made, and when it never is

A face is made in exactly three places, all through `provision`:

1. `employee_service.create_draft`, the wizard: the new employee's face is **approved** with its record.
2. `org_service.create_person` by a person (the older quick-add route): approved.
3. Start-up (`init_db` calls `ensure_all`): any employee without a face gets a **proposed** one. This is how Claude Krish and any employee from an older database get theirs.

`provision` returns the face that is there if there is one. After that only two things write a definition: `replace` (an approved request, below) and `repair` (which must reproduce the stored fingerprint). Tests prove the face is identical after: signing in again, a model change, a voice change, a profile or department change, a rename and promotion, every lifecycle step including pause, suspension, return from suspension and approval, mute, interrupt, pause and resume work, the emergency stop and its clearing, three restarts, a restored backup, and a generator revision that would now make something different.

**Concurrency.** `provision` takes the database write lock (`BEGIN IMMEDIATE`) before it reads, so a read that decides what to write cannot go stale, and the primary key refuses a second row. Eight threads and four separate processes asking for the same employee's face at the same moment get one face; tested.

**No two employees share a face.** The signature is unique, and a replacement is chosen to differ from the face it replaces.

## Approval and replacement

Settings can never regenerate a face: an unknown setting (`definition`, `seed`, `body_color`, `regenerate`, ...) is refused with that explanation. A new face is a person's decision:

1. A person writes why and requests it: `POST /api/face/identities/{id}/replacement`. This creates an ordinary Echo approval, `replace_visual_identity`, **bound** to this employee and this revision (`{"person": id, "revision": n}`).
2. A person decides it in Approvals, like any sensitive action. An AI employee cannot.
3. A person makes the new face: `POST .../replace` with the approval's number. The approval is checked and used up in the same transaction (one use, the requester, their permissions at the time, no expiry or revocation); a different employee, an older revision or a second use is refused. The new face is chosen to differ from the old, stored as revision *n* + 1, and the old one is written to the history.

Approving a proposed face is `POST .../approve` by a person.

Changing the **material** (flat, glass, fluffy) is a person's change too, recorded in the history with the face it came from, and it does not change the face: the definition, colours, seed and revision stay.

## How it is shown

`visual_prefs`: provider (`open-bot-avatar`, `static-portrait`, `disabled`), video (`auto`, `on`, `off`), quality (`automatic`, `standard`, `enhanced`, `power-efficient`, `static`), reduced motion (`system`, `on`, `off`), automatic resource allocation. They change what is drawn and how much it costs, never which face it is. `audio2face` is listed, marked not available, and refused with its real reason ([future GPU providers](future-gpu.md)).

Only a person with the *organization* capability can change any of this. An AI employee has no way to change its own face or anyone else's: every write path requires a human actor. A viewer's own "animated faces" switch is local to that viewer's page and changes nothing stored.

## Who sees what

| | Approved face | Proposed face, seed and history, settings |
| --- | --- | --- |
| Anyone signed in | the definition, colours, material, portrait | nothing: the portrait route and the identity route answer 404 |
| Administrator | everything | everything |

An unauthenticated request is refused (401) everywhere. The portrait route validates the employee, serves `image/svg+xml` with `X-Content-Type-Options: nosniff` and a policy that forbids script and style (`default-src 'none'; style-src 'none'; sandbox`), and sets no cookie.

## Backup and restore

The three tables are in the same SQLite file as everything else, so Echo's backups (`docs/runbooks/backup-recovery.md`) carry them and a restore brings back exactly the faces that were there; tested by backing up a database with faces, opening the copy and comparing every row. A restore needs nothing run afterwards.

## Recovery

`GET .../verify` (administrator) checks, without changing anything: the definition parses and passes the checker, both colours are `#rrggbb`, the material is known, the stored portrait equals the portrait redrawn from the definition, and the fingerprint matches. It names each problem.

`POST .../repair` rebuilds what is derived, and accepts a rebuild **only if its result has exactly the fingerprint the face was stored with**:

| Problem | What repair does |
| --- | --- |
| the portrait is missing or wrong | redraws it from the definition; same fingerprint, so it is the same face |
| the definition is damaged | makes it again from the stored seed, nonce and generator revision; accepted only if the fingerprint matches |
| anything else was changed (a colour, the depth, the generator revision no longer available) | changes **nothing** and reports it, with the way out: restore the database from a backup |

A repair can therefore never make a new face. A missing `visual_prefs` row means the defaults and is put back at the next start.

## HTTP routes (`/api/face/...`)

| Route | Who | What |
| --- | --- | --- |
| `GET providers` | signed in | the providers, their availability and reason, the choices |
| `GET identities`, `GET identities/{id}` | signed in (proposed ones: administrator) | the face(s) and how shown |
| `GET portrait/{id}.svg` | signed in (proposed: administrator) | the neutral portrait |
| `GET identities/{id}/history`, `GET .../verify`, `GET .../replacement` | administrator | history, integrity check, where a replacement request stands |
| `PUT identities/{id}/preferences` | administrator | how it is shown |
| `POST identities/{id}/approve`, `/material`, `/replacement`, `/replace`, `/repair` | administrator, a person | the changes above |
