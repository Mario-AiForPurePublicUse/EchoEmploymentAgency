# Versioning

Four numbers, kept apart on purpose. Changing one does not change another.

| Number | Where | Now | Changes when |
| --- | --- | --- | --- |
| **Face Engine version** | `face-engine/VERSION`, `backend/app/face/__init__.py` (`VERSION`), stored in each face as `face_engine` | 0.1.0 | the module's behaviour changes: new states, providers, checks or screens. Minor for a feature, patch for a fix. A test requires the two places to agree. |
| **Open Bot Avatar version and revision** | `docs/upstream.md`, `backend/app/face/__init__.py` (`UPSTREAM`), `web/vendor/.../SHA256SUMS` | 0.5.2 at `e10afe49…` | a person upgrades the bundled renderer ([rebuild steps](install.md#rebuilding-the-vendored-renderer)) |
| **Definition contract** | `backend/app/face/__init__.py` (`CONTRACT`), `definition.version`, stored as `contract` | 1 | the renderer changes its definition format. Existing faces are checked against the contract they were made under. |
| **Generator revision** | `generator.GENERATOR_REVISION`, stored as `generator_revision` | `echo-face-gen/1` | anything that would make a seed produce a different character. The golden-face test fails until the revision is changed on purpose. |

Echo itself is versioned by its changelog (4.2.0 added this module). The database schema version did not change: the new tables are created by `CREATE TABLE IF NOT EXISTS` at start.

## Rules

- A face is stored in full, so **a new generator revision changes what new employees get and never touches a face that exists**; a test makes the generator produce something else and checks every stored face is identical.
- A new revision keeps `character_from` for the old one available if repair-from-seed is to work for faces made under it; otherwise repair reports that it cannot and the way out is a backup.
- Upgrading the renderer is a Face Engine release: a new pinned revision, new hashes, a check of every custom pose against the new `Pose` fields, and the tests.
- The browser refuses a definition whose `version` is not 1, so a face made for a later contract is never half-drawn by an older engine.
