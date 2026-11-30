# Backup, restore and health

Works the same on a Mac and on Windows. Replace `./Echo.command` with `Echo.bat` on Windows.

## What is protected

The whole of Echo's state is one SQLite file (`data/echo.sqlite3`, or where `ECHO_DB` points). Keep it on the computer's own disk. Not in OneDrive, iCloud, Dropbox, Google Drive or on a network share: a sync client can copy or lock the file while Echo writes to it, and SQLite's locking does not work over a network file system. `./Echo.command health` and Administration, Overview warn when the path looks like one.

## Before an upgrade

The first start of a new version that changes the database copies it first, next to it: `data/echo.sqlite3.v3.bak` is the database exactly as version 3 left it (once; an existing copy is kept). The upgrade only adds, but this is the one copy of the old shape. To go back: stop Echo, keep the upgraded file aside, copy the `.bak` over `echo.sqlite3`, and run the older version.

## Backups

- **Automatic.** The background worker makes one every `ECHO_BACKUP_HOURS` (default 24; 0 turns it off), keeps the newest `ECHO_BACKUP_KEEP` (default 14), and writes them to `data/backups` (`ECHO_BACKUP_DIR` to change). Each is a consistent copy taken with SQLite's own backup call, so it is safe while Echo runs, and it is checked before it is kept: a copy that fails its check is removed and the failure is reported.
- **By hand.** `./Echo.command backup`, or Administration, Overview, Back Up Now.
- **Where to also keep one.** A backup on the same disk does not survive the disk. Copy `data/backups` to another drive on a schedule you control.

## Prove a backup works

A backup is only trusted once it has been restored. `./Echo.command check-backup` (the newest, or name a file) restores it into a temporary file, runs SQLite's integrity check, and compares every table's row count with the live database. Differences mean what changed since the backup, not a fault. Administration has a Check button per backup.

## Restore

1. Stop Echo (Ctrl+C in its window, or end the service).
2. `./Echo.command check-backup data/backups/<file>` to be sure it is good.
3. Move the damaged database aside (rename `echo.sqlite3` to `echo.sqlite3.damaged`; keep it until you are sure). Also move `echo.sqlite3-wal` and `echo.sqlite3-shm` if they exist.
4. `./Echo.command restore data/backups/<file> data/echo.sqlite3`. It refuses to overwrite an existing file.
5. Start Echo. Sign-ins, conversations, tasks, employees, products and tickets are as they were at the backup. Anything after it is gone: for the support mailbox, the next cycle re-reads mail newer than the restored cursor and does not duplicate tickets, because every message id is stored once.

## Health

`./Echo.command health` and Administration, Overview run independent checks and say what each found: database consistency, schema version, database location, free disk (warning below 1 GB), background worker last run, last worker problem, jobs with an expired lease or waiting for reconciliation, emergency stop, backup age, support mailbox. A check that cannot run is reported as failed with the reason. The exit status is 1 if any check failed. The worker raises an Infrastructure notification for a failing check once a day.

## Always on

`infrastructure/service/` has a Mac launchd file and a Windows Task Scheduler file. They are templates and are not installed by Echo. See its README.

## Not verified

A restore on a Windows PC, a backup of a database larger than the test data, and a restore while a sync client is running were not tried.
