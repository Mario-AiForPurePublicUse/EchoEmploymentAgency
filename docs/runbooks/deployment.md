# Running Echo and keeping it running

Version 4.1.0. Echo runs on the owner's computer (today a Mac; Windows later) and is reached over Tailscale. Nothing below is installed by Echo: the files in `infrastructure/service/` are templates you copy and edit.

## Start, stop, check

| What | Mac | Windows |
| --- | --- | --- |
| Start, with a browser | `./Echo.command` | `Echo.bat` |
| Start for the tailnet, kept running | `./Echo.command start --host tailscale --supervise` | `Echo.bat start --host tailscale --supervise` |
| Check | `./Echo.command health` | `Echo.bat health` |
| Back up, check a backup | `./Echo.command backup`, `check-backup` | same with `Echo.bat` |

The launcher checks first: if Echo already answers at that address it says so and starts nothing; if another program has the port it says which command finds it (`lsof -nP -iTCP:8770 -sTCP:LISTEN` on a Mac, `netstat -ano | findstr :8770` on Windows) and does not start; if the list of Python packages changed since the environment was made it updates it (and, without a network, starts anyway with a warning if Echo can still run). Ctrl+C or a termination request closes the database and the background worker cleanly.

## Keeping it running safely

`--supervise` restarts a server that stopped after it was working: pauses of 1, 2, 5, 10 and 30 seconds, at most 5 restarts within 10 minutes. A run that lasted a minute or more starts the count again. A server that never answered (a refused database, a missing package, a port taken) is **not** started again: starting again changes nothing, and the real message is on the screen. When it gives up it writes `data/crash-loop.json` and exits with 0, so a service manager that restarts only after a failure does not start the loop again; `health` then fails "Server restarts". Read the log, fix the cause, then `start --reset-crash-loop`.

Service templates: `infrastructure/service/com.echo.agency.plist` (a Mac LaunchAgent: starts at login, `KeepAlive` only after a failure, at least 30 seconds between starts) and `echo-task.xml` (Windows Task Scheduler: at sign-in, three restarts one minute apart after a failure). Both run `--supervise`. Not installed by Echo and not tried on a Windows PC.

## Settings that matter

See the README's table. For a normal private installation: leave `ECHO_ALLOW_ACTIVATION=0`; keep `ECHO_HOST` on `127.0.0.1` behind `tailscale serve` ([tailscale-https.md](tailscale-https.md)) or on `tailscale`; keep the database on a local disk, not in a synced folder (`health` warns).

## After an update

`git pull`, start as usual. The first start of a version that changes the database keeps a copy and upgrades; read [backup-recovery.md](backup-recovery.md) first for a version that says it changes the database version.
