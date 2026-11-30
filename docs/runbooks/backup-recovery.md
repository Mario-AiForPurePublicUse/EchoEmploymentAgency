# Backup, upgrade, restore and rollback

Works the same on a Mac and on Windows. Replace `./Echo.command` with `Echo.bat` on Windows.

## What is protected

The whole of Echo's state is one SQLite database (`data/echo.sqlite3`, or where `ECHO_DB` points). Keep it on the computer's own disk. Not in OneDrive, iCloud, Dropbox, Google Drive or on a network share: a sync client can copy or lock the file while Echo writes to it, and SQLite's locking does not work over a network file system. `./Echo.command health` and Administration, Overview warn when the path looks like one.

Files beside the database while Echo runs (SQLite write-ahead log mode):

| File | What it is | Rule |
| --- | --- | --- |
| `echo.sqlite3` | The main file. Not the whole truth while Echo runs: recent commits may sit only in the `-wal` file. | Never copy it alone while Echo runs. |
| `echo.sqlite3-wal` | Commits not yet merged into the main file. Losing it loses those commits. | Never delete it. It belongs to that exact main file; do not pair it with another. |
| `echo.sqlite3-shm` | A rebuildable index over the `-wal` file. | Safe to lose when Echo is stopped. |
| `echo.sqlite3.v4.bak` | The database exactly as version 4 left it, made once before the upgrade to version 5. Read-only, never replaced. | Keep it until you are sure of the upgrade. |
| `echo-<time>.sqlite3` in `data/backups` | A backup: one self-contained file, no `-wal` or `-shm`. | Made only by Echo's backup command. |

To copy a running database, use Echo's backup (below). It uses SQLite's own backup call, which includes everything committed, including what is still in the `-wal` file, and does not need Echo stopped. Copying the files by hand while Echo runs can produce a copy that is missing commits or is damaged. When Echo is stopped cleanly the `-wal` file is merged and removed; if it is still there after a stop, keep it together with the main file.

## What an upgrade does

The first start of a version that changes the database (4.0.0 to 4.1.0 changes version 4 to version 5):

1. Makes `echo.sqlite3.v4.bak` with SQLite's backup call into a `.partial` file, renames it only when it is whole, and makes it read-only. If it already exists it is kept and never overwritten, so a second attempt cannot replace the pristine copy.
2. If that copy cannot be made (disk full, permission), Echo stops with the reason and **changes nothing**.
3. Runs the upgrade in steps. Each step is idempotent: a start that is killed in the middle leaves a database that is still readable, and the next start repeats the step.
4. Adds tables and columns, keeps every old row. One table (`acknowledgments`) is rebuilt to widen its states, copying every row.
5. A file that is not a readable SQLite database, or one that is newer than this Echo, stops the start with a plain message and is not touched.

Tested with databases made by the real 3.0.0 and 4.0.0 code (`tests/integration/test_recovery.py`): every row identical after the upgrade, killed mid-upgrade then restarted, disk-full copy failure, unreadable file, repeated upgrades, a database from the future, and rollback.

## Upgrading the live instance (you run this; Echo does not do it for you)

Do this in a quiet moment. Nothing below needs the Internet except the `git pull`.

1. **Back up the running 4.0.0 first.** In the running Echo open Administration, Overview, **Back Up Now**. (4.1.0's own `backup` command would upgrade the database before copying, so take this one with the version that is running.) Note the file name it reports, in `data/backups`.
2. **Copy that backup somewhere else** (another drive or a USB stick). A backup on the same disk does not survive the disk.
3. Stop Echo (Ctrl+C in its window, or end the service). Wait until it has exited.
4. `git pull` (or put the 4.1.0 folder in place).
5. Start Echo the normal way (`./Echo.command start --host tailscale`). The first start upgrades the database. The window says what it is doing; if it stops, it says why and the database is untouched or repeatable.
6. **Verify:**
   ```bash
   ./Echo.command health
   ```
   Every line should be `OK` (a `WARN` for the disk or the mailbox is information). Then sign in and check that your conversations, tasks, employees, products and tickets are there. Administration, Overview shows the version (4.1.0) and the database version (5).
7. Leave `data/echo.sqlite3.v4.bak` and the backup from step 1 in place for at least a week.

## Rolling back to 4.0.0

Rolling back **discards everything done in Echo after the snapshot you restore**: new messages, tasks, tickets, approvals, and so on. A 4.0.0 Echo refuses to start on a version 5 database ("made by a newer version"), so the only way back is to restore a version 4 file.

1. Stop Echo.
2. Keep the upgraded database aside, do not delete it:
   ```bash
   mv data/echo.sqlite3 data/echo.sqlite3.v5-kept
   mv data/echo.sqlite3-wal data/echo.sqlite3.v5-kept-wal   # only if the file exists
   mv data/echo.sqlite3-shm data/echo.sqlite3.v5-kept-shm   # only if the file exists
   ```
3. Put the version 4 file in place. Use the backup from upgrade step 1 (taken just before, so the least is lost) or `data/echo.sqlite3.v4.bak` (identical to the database at the moment of the first 4.1.0 start):
   ```bash
   cp data/backups/<the file from step 1> data/echo.sqlite3
   ```
   (`copy` on Windows.) The `.bak` file is read-only on purpose and a copy of it keeps that flag, so Echo could not write to it. Make the copy writable: `chmod u+w data/echo.sqlite3` (Windows: `attrib -r data\echo.sqlite3`). A file from `data/backups` is not read-only and needs nothing.
4. Check out 4.0.0 (`git checkout b6d431b`, or your 4.0.0 folder) and start Echo. It opens the version 4 database as it was.
5. Anything done between the snapshot and the rollback is only in `data/echo.sqlite3.v5-kept`. It is not merged back automatically.

## Backups

- **Automatic.** The background worker makes one every `ECHO_BACKUP_HOURS` (default 24; 0 turns it off), keeps the newest `ECHO_BACKUP_KEEP` (default 14), and writes them to `data/backups` (`ECHO_BACKUP_DIR` to change). Each is a consistent copy taken with SQLite's own backup call, so it is safe while Echo runs and while it is writing, and it is checked before it is kept: a copy that fails its check is removed and the failure is reported. Tested with a writer thread committing throughout the backup and an unflushed `-wal` file.
- **By hand.** `./Echo.command backup`, or Administration, Overview, Back Up Now.
- **A backup has to be of the same version as the Echo that checks it.** `check-backup` and `restore` verify the file against the running Echo's database version and refuse an older or newer one. To restore a version 4 file, run 4.0.0.

## Prove a backup works

`./Echo.command check-backup` (the newest, or name a file) restores it into a temporary file, runs SQLite's integrity check, and compares every table's row count with the live database. Differences mean what changed since the backup, not a fault. Administration has a Check button per backup.

## Restore (same version)

1. Stop Echo.
2. `./Echo.command check-backup data/backups/<file>` to be sure it is good.
3. Move the damaged database aside (`echo.sqlite3`, and `echo.sqlite3-wal` and `echo.sqlite3-shm` if they exist). Keep them until you are sure.
4. `./Echo.command restore data/backups/<file> data/echo.sqlite3`. It refuses to overwrite an existing file.
5. Start Echo. Everything is as it was at the backup; anything after it is gone. For the support mailbox, the next cycle re-reads mail newer than the restored cursor and does not duplicate tickets, because every message id is stored once.

## When Echo will not start

| The message says | What happened | Do |
| --- | --- | --- |
| `could not make its safety copy first ... Nothing was changed` | The disk is full or the folder is not writable. | Free space or fix the permission, start again. |
| `is not a readable Echo database` | The file is damaged or is not a database. It was left exactly as it is. | Restore a backup (above). Keep the damaged file. |
| `made by a newer version` | This Echo is older than the database. | Run the newer version, or restore an older backup. |
| `could not be opened or changed` | Another program has the file open, or the disk is full. | Close the other program or free space. Nothing was discarded. |

## Health

`./Echo.command health` and Administration, Overview run independent checks and say what each found: database consistency, schema version, database location, free disk (warning below 1 GB), background worker last run, last worker problem, jobs with an expired lease or waiting for reconciliation, emergency stop, backup age, support mailbox. A check that cannot run is reported as failed with the reason. The exit status is 1 if any check failed. The worker raises an Infrastructure notification for a failing check once a day.

## Always on

`infrastructure/service/` has a Mac launchd file and a Windows Task Scheduler file. They are templates and are not installed by Echo. See its README.

## Verification status

| Claim | State |
| --- | --- |
| Upgrade from real 3.0.0 and 4.0.0 databases keeps every row | Integration-tested on macOS (and in CI on Windows once it passes there) |
| Killed mid-upgrade, then restarted | Integration-tested (`os._exit` inside the upgrade) |
| Safety copy fails, nothing changes | Integration-tested with a simulated full disk |
| Unreadable and future-version files | Integration-tested |
| Backup during concurrent writes, with an unflushed `-wal` | Integration-tested |
| Rollback to 4.0.0 | Integration-tested: 4.0.0 refuses the version 5 file; restoring the version 4 copy works and later work is gone |
| Real power loss, a full real disk, a Windows PC | Not tried |
| The live instance | Not touched by this work |

## Faces (4.2.0)

The face of every AI employee is in three tables of the same database file (`visual_identities`, `visual_history`, `visual_prefs`), so every backup carries the faces and a restore brings back exactly the faces that were there. Nothing else needs to be copied or run.

**Upgrading from 4.1.0.** The first start on 4.2.0 creates those tables (the schema version stays 5, so no copy of the old database is kept beside it: take your own backup first, as in step 1 above) and gives every employee without a face a **proposed** face, recorded in the activity log. Nothing existing changes: pictures stay until you approve a face.

**Going back to 4.1.0.** Stop Echo, restore the backup you took, start 4.1.0. If you would rather keep the new data, 4.1.0 simply ignores the three tables.

**Checking a face.** Administration, Employees, Manage, Visual Appearance, *Check Integrity*. A missing or wrong portrait is redrawn by *Repair*, and a damaged definition is made again from its stored seed, but only if the result has exactly the fingerprint the face was stored with. If it does not, nothing is changed and the way out is to restore from a backup.

**Never** edit these tables by hand: `visual_history` refuses changes, and a face edited behind Echo's back fails its integrity check.
