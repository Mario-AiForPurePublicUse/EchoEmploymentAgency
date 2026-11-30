# Always-on service files

Templates that keep Echo running without anyone opening a window. They are not installed by Echo, and Echo never changes the computer's start-up settings itself.

| System | File | What it does |
| --- | --- | --- |
| Mac | `com.echo.agency.plist` | A launchd agent: starts at login, restarts if Echo stops |
| Windows | `echo-task.xml` | A Task Scheduler task: starts at sign-in, restarts every minute if Echo stops |

Both run `scripts/echo.py start --host tailscale`, so Echo listens on the Tailscale address only. The launcher refuses to start a second copy: if Echo already answers on that address it only reports it.
Replace `/PATH/TO/Echo-Employment-Agency` (or `C:\PATH\TO\Echo-Employment-Agency`) with the real folder first.

Keep the database on a local disk, not in OneDrive, iCloud, Dropbox or a network share. `Echo.command health` and the Administration screen warn if it is.
