# Audit: Windows and Mac, and what an app store release needs

Date 2026-11-28. Code audited: 3.0.0 (commit `0b3e5d7`). Fixes made during the audit are in 3.1.0.
Two parts: [1. Windows and Mac](#1-windows-and-mac) and [2. App store readiness](#2-app-store-readiness).

How to read the evidence column: **Run** means it was executed on a Mac (Python 3.15.2) during this audit. **Read** means found by reading or searching the code. **Source** means taken from the page linked at the end, which is not Echo's code. **Not run** means no Windows PC was available, so the claim waits for the GitHub Actions run or for Krish's PC.

---

## 1. Windows and Mac

### Result

Echo's code was already close to system-neutral. The Python side uses `pathlib`, UTF-8 everywhere, UTC time strings and no process, signal or file-permission calls. The real differences were in the launcher: six separate files per system, a few start-up behaviours that depended on how the system hands a signal or a file to Python, and no single thing to double-click. All of that is fixed. What remains different between the systems is listed in [what cannot be made the same](#what-cannot-be-made-the-same).

### Findings

| # | Finding | Where | Effect | Status | Evidence |
| --- | --- | --- | --- | --- | --- |
| 1 | No single file to run. Three `.sh` and three `.cmd` wrappers, a different command per system | `scripts/` | Two sets of instructions, two sets of files to keep correct | **Fixed.** `Echo.command` (Mac) and `Echo.bat` (Windows) in the root, both calling `scripts/echo.py`. The six wrappers are removed | Run: fresh copy, first start through the Mac file |
| 2 | Ctrl+C ended the server by force. The launcher ran it with `subprocess.run`, which waits about a quarter of a second for the child after Ctrl+C and then kills it | `scripts/echo.py` | The server could be killed before it closed its database and its background worker | **Fixed.** The launcher waits up to 10 seconds for the server to close, then ends it | Read the standard library behaviour. Run: Ctrl+C sent to the process group gave exit code 0, shutdown lines in the log, port closed |
| 3 | `.env` saved by Windows Notepad starts with a UTF-8 marker. It became part of the first variable name, so `ECHO_HOST` was silently ignored | `scripts/echo.py` `load_env` | On Windows the first setting in `.env` would not apply | **Fixed.** Read with `utf-8-sig`. CRLF line endings were already fine | Run: unit test with the marker and CRLF |
| 4 | A relative `ECHO_DB` was read from two different folders. The server ran from the repository root, the account commands from `backend/` | `scripts/echo.py`, `core/config.py` | The password could be set in one database and the server could open another | **Fixed.** A relative path is read from the repository root | Read. Run: all integration tests |
| 5 | `has-passwords` used exit code 1 for "nobody has a password", and a crash also exits 1 | `backend/app/cli.py` | A real start-up error, such as a database from another version, looked like "no password yet" and the launcher asked for a password first | **Fixed.** "Nobody" is now exit code 3; any other failure stops with its own message | Read |
| 6 | Starting twice failed with an address-in-use error | `scripts/echo.py` | Double-clicking again showed a failure | **Fixed.** The launcher asks `/api/health` first. If Echo answers, it only opens the browser. Anything else on the port still produces the system's own message | Run: second launch exited 0 with "already running" |
| 7 | The health check could be routed through a system proxy | `scripts/echo.py` | Office Windows PCs often set one; a proxy can intercept `127.0.0.1` | **Fixed.** The check ignores proxies | Read |
| 8 | Messages told the user to run `scripts/set-password` | Sign-in error, `auth.py`, docs | Pointed at files that no longer exist | **Fixed.** They name `Echo.command` and `Echo.bat` | Read |
| 9 | `.github/workflows/tests.yml` was an empty file | `.github/` | No test ever ran on any system | **Fixed.** Runs all three test commands on `windows-latest` and `macos-latest`, Python 3.11 and 3.13 | Not run. It runs when this is pushed |
| 10 | `.gitattributes` had no rule for `.command` | `.gitattributes` | A `.command` file with Windows line endings fails on a Mac (`bad interpreter`) | **Fixed** | Read |
| 11 | Windows takes file types from its registry, where `.js` is sometimes plain text; a browser refuses a script served that way | `backend/app/main.py` | The interface would not load on some Windows PCs | Already handled: the four types are set in code | Read |
| 12 | Virtual environment layout: `Scripts\python.exe` on Windows, `bin/python` elsewhere | `scripts/echo.py` `venv_python` | None, if chosen correctly | Unavoidable and kept to one line | Run (Mac). Unit-tested for both |

### Checked and fine

| Area | What was checked | Evidence |
| --- | --- | --- |
| Python code | Searched `backend/`, `scripts/` and `tests/` for `os.name`, `sys.platform`, `fork`, `signal`, `fcntl`, `msvcrt`, `chmod`, symlinks, `zoneinfo` (Windows has no time-zone database by default), `strftime` codes that only exist on Unix, hard-coded `/tmp` or drive letters, and `open()` without an encoding. The only hits are the launcher's own and the test that proves the backend never starts a process | Read |
| Files | Every read and write of text states `encoding="utf-8"`. Paths are `pathlib` objects | Read |
| Child processes | `PYTHONUTF8=1` is set for every child, and the password goes to the account command as UTF-8 bytes, so a non-ASCII password means the same on both | Read. Run (Mac) |
| Console output | The launcher's own messages are ASCII, so no console code page can garble them | Read (byte check) |
| SQLite | Features used (`ON CONFLICT DO UPDATE`, savepoints, triggers, WAL, `secure_delete`) are older than the SQLite that ships with Python 3.11 on both systems. No `RETURNING`, JSON or FTS functions | Read |
| Repository names | 254 tracked files. None has a character Windows forbids, a reserved name (`con`, `aux`, `nul` and so on), a trailing dot or space, or a name that differs from another only by case. The longest path is 50 characters, against Windows' 260 | Run |
| Front end | Font stacks end in `Segoe UI`, `system-ui`, `Roboto`. No Mac-only symbols (one `✓`, which Windows fonts have). The Enter-to-send option tests both `metaKey` and `ctrlKey`. No branch on `navigator.platform` | Read |
| Paths with spaces | The whole first start, with the environment built, ran from a folder named `Echo Employment Agency` | Run |
| Tests | 248 integration, 25 coordinator, 19 launcher: all pass on the Mac | Run |
| Real data | The live `data/echo.sqlite3` was not opened by any test or smoke run; its modification time was identical before and after | Run |

### What cannot be made the same

| Difference | Why | What Echo does |
| --- | --- | --- |
| The file you double-click | Windows runs `.bat`; a Mac runs `.command`. One file name cannot be both | Two files with the same job and name, one line each of logic |
| Where Python is in `.venv` | Set by Python's own `venv` | One function, tested for both |
| Where the Tailscale program is | The Mac app keeps it inside the app; Windows in `Program Files` | Looks on `PATH` first, then both known places |
| Firewall | Windows needs the inbound rule in the README for the Tailscale range; a Mac may ask once whether Python may accept incoming connections | Documented |
| Stopping | Windows' command prompt may ask "Terminate batch job (Y/N)?" after Ctrl+C | Documented; answer Y |
| Downloaded files | A `.command` from a downloaded zip is quarantined and has lost its run permission; Windows may show a "Windows protected your PC" or security warning for a downloaded `.bat` | A git clone avoids both. The README gives the Mac steps |

### Not verified, and how to find out

- **`Echo.bat` on a real Windows PC.** It was written without labels or `goto` (`cmd` is known to mishandle labels in files with LF-only line endings, which a zip download can produce) and with plain `&&` chaining, and is ASCII with CRLF endings, which a test enforces. It has not been executed. First check on the PC: double-click it with Python 3.11+ installed, and again with none (it should print the install message and wait).
- **The test suite on Windows.** The workflow answers this on the first push. Two places most likely to differ are reading the database file while SQLite has it open (`test_voice.py`) and removing temporary folders; both already ignore cleanup errors.
- **`py -3` and `python` on Windows.** `Echo.bat` tries the Python launcher first, then `python`, and accepts either only if it reports 3.11 or newer. A Microsoft Store `python` stand-in that is not installed is skipped by the same test.
- **A folder that OneDrive, iCloud Drive or Dropbox syncs.** SQLite in WAL mode keeps extra `-wal` and `-shm` files next to the database, and a sync client can hold or duplicate them. This is general SQLite experience and was not tried here. Keep Echo's folder out of a synced folder, or point `ECHO_DB` at a file that is not synced. OneDrive's folder backup can sync the Desktop.
- **Do not copy `.venv` between systems.** It holds that system's Python. It is not in git, so a clone is always clean.

### Left alone, for your decision

Ten files named `README(1).md` or `README(2).md` came in with the first commit: in `backend/`, `docs/`, `frontend/` (two), `models/`, `models/evaluations/`, `orchestrator/`, `projects/` and `sandbox/` (two). Eight are empty; `frontend/README(1).md` (1483 bytes) and `sandbox/README(1).md` (751 bytes) have text. They are legal on both systems and nothing refers to them. `scripts/backup.sh`, `scripts/healthcheck.sh` and the three `docs/runbooks/*.md` files are empty, and `backup.sh` and `healthcheck.sh` would be Mac-only if filled in as shell scripts: write them as `echo.py` commands.

---

## 2. App store readiness

### Short answer

Echo is not close, and a public store listing is probably the wrong goal for it. Echo is one organization's office: one human account, one SQLite file on a PC, reachable only over Tailscale, agents that do not answer yet. An app store expects a packaged client, a server a stranger can reach, finished features, a privacy policy and a way to review the product. What fits Echo's purpose is **private distribution** (below), and the public path is a checklist for later, if Echo ever becomes a product for other companies. The separate iPhone app, AiNanban, is the one designed for the public store.

Decide the channel first; the work differs by an order of magnitude.

| Channel | Who can install | What it takes | Fit |
| --- | --- | --- | --- |
| **Installable web app** (home-screen icon, no store) | Anyone on the tailnet who opens the address | A manifest, icons, a service worker and https. Days | **Best first step.** No store review, no fee |
| **Private builds**: Apple TestFlight, Apple Business Manager Custom Apps, Google Play internal testing | People you name | A native wrapper, a developer account, signing. Weeks | Good if Krish's team want a real app icon and push messages |
| **Microsoft Store** | Public or private | A packaged Windows app (MSIX). A free individual account | Possible later; needs the server bundled |
| **Public listing** (App Store, Google Play) | Anyone | Everything in the gap list below | Only if Echo becomes a product for other companies |

### Gap list

Sizes are relative: S a day or less, M days, L weeks, XL a project of its own. They are estimates, not measurements.

#### A. The app itself

| Gap | Today | Needed | Size |
| --- | --- | --- | --- |
| A packaged client | A web page served by the Python process | A web-app manifest and service worker (installable web app), or a native wrapper around the same page (Capacitor is the usual tool) | M |
| Icons and screenshots | One inline SVG favicon; no icon files, no launch screen, no screenshots | App icon set (store listing needs a 1024 px icon), maskable and touch icons, store screenshots at each device size | S–M |
| Build numbers | Versions in `docs/changelog.json` (3.1.0) | Stores need a build number that only goes up for every upload, kept next to the version | S |
| Windows and Mac desktop apps | A launcher that needs Python | A bundled executable (for example PyInstaller around the server), then MSIX for the Microsoft Store. The Mac App Store requires the sandbox ([Source](#sources)); a bundled server and a call to the `tailscale` command fit it badly, so a Mac would ship outside the store, signed with a Developer ID and notarized ([Source](#sources)) | XL |

#### B. Reaching the server

| Gap | Today | Needed | Size |
| --- | --- | --- | --- |
| https | Plain `http://100.x.x.x` over Tailscale. The microphone, camera and screen share are refused on it | `tailscale serve` gives the machine an https address on the tailnet (turn on HTTPS certificates in the Tailscale admin console; check `tailscale serve --help` for your version). iOS and Android block plain-http connections from apps by default, so a wrapped app needs this | S |
| A server a reviewer can reach | Tailscale only, by rule | Apple asks for a demo account or a fully featured demo mode ([Source](#sources)). A reviewer cannot join your tailnet. A separate demo server with sample data, reachable publicly over https, and a demo login for the review notes. `tailscale funnel` would expose the real server, which breaks the Tailscale-only rule, so use a separate one | M |
| Hosting a stores can rely on | One PC | Always-on hosting, backups (the backup and recovery runbooks are empty), monitoring | L |

#### C. Finished product

| Gap | Today | Needed | Size |
| --- | --- | --- | --- |
| Agents do not answer | No model is connected. Messages wait, nobody joins a call, Autopilot starts nothing | A connected model. Apple's completeness rule asks for final versions with placeholder content removed, and its minimum-functionality rule has been applied to apps that add little beyond a website ([Source](#sources); the rejection wording was not available to read) | L |
| Sample content | A new database fills with sample tasks, messages and usage | Start empty (`ECHO_SAMPLE=0`), with first-run guidance | S |
| Voice between people | One person per call; no group audio | Either finish it (LiveKit, see `docs/architecture/voice.md`) or do not advertise calls | L |
| Push notifications | None; the screens poll | Needed for approvals and messages to reach a phone that is closed | M–L |
| Humans beyond Krish | One human account is seeded. No screen creates another sign-in, and a forgotten password can be reset only by running the launcher on the server | Invite and create accounts in the app, an admin reset, and a recovery path | M |

#### D. Privacy and legal

| Gap | Today | Needed | Size |
| --- | --- | --- | --- |
| Privacy policy | None | A public page, linked in the store listing and in the app | M (writing) |
| Data inventory for the store forms | Not written | Apple's privacy details and Google's Data safety form must list what is collected. Echo stores names, messages, voice transcripts (opt-in, 30 days), support emails with their senders' addresses, task and organization data, and sign-in addresses with browser names | S |
| Sharing with a model company | Nothing is sent: no model connected | When one is, message content leaves Echo. Apple's guideline 5.1.2(i), added in 2025, asks apps to say where personal data goes, including to third-party AI, and to ask permission; check the current wording when you submit | S–M |
| Account and data deletion | No delete or export in the app (searched) | Apple requires in-app account deletion when an app lets people create an account ([Source](#sources)). Echo has no in-app sign-up, so this may not apply; still add a request path, and a way to remove a customer's support data on request | M |
| Terms of use and support page | The support mailbox exists but is not connected; no support web page | A support URL that works at review time, and terms | S–M |
| Licence | None chosen | Choose one before others receive the code | S |
| Age rating and export questions | Not answered | Store questionnaires. Echo uses standard https and password hashing | S |
| Generated-content rules | None built | Google Play has a policy for apps with AI-generated content (in-app reporting); check it when a model is connected | S–M |

#### E. Security hardening

| Gap | Today | Needed | Size |
| --- | --- | --- | --- |
| Security headers | None set (`Content-Security-Policy`, `X-Frame-Options`, `Referrer-Policy`, `Strict-Transport-Security`) | Add them once https is in place | S |
| Cookie | `HttpOnly`, `SameSite=Strict`, `Secure` only when the page is https | Already right once https is used | none |
| Sign-in | Rate limited per address; passwords 10+ characters; sessions listed and revocable | Two-step sign-in and account recovery are expected for a public product | M |
| Crash and error reporting | The server's log only | Something that tells you when the app fails on someone's phone | S–M |

### Directions

**Path A, installable web app (recommended first, no store, no fee).**
1. Turn on HTTPS certificates in the Tailscale admin console, then run `tailscale serve` for port 8770 on the machine that hosts Echo. Open the `https://…ts.net` address it prints. The microphone, camera and screen share now work from other devices.
2. Add `frontend/manifest.webmanifest` (name, `display: standalone`, `start_url`, `theme_color`, 192 and 512 px icons, one maskable) and the `<link rel="manifest">`, `apple-touch-icon` and `theme-color` tags in `index.html`.
3. Add a small service worker that caches the shell. Keep every `/api/` call off the cache.
4. On an iPhone use Safari, Share, Add to Home Screen. On Android or desktop Chrome use Install.

**Path B, a private native app (TestFlight or Custom Apps; Play internal testing).**
1. Do Path A first. The wrapper loads that https address.
2. Create a Capacitor project in a new `apps/mobile/` folder pointing at the https address. Add native pieces that justify a native app: push notifications, and the microphone and camera permission text (`NSMicrophoneUsageDescription`, `NSCameraUsageDescription` on iOS). Browser speech recognition and screen sharing may not exist in a wrapped web view; test on a device before promising them.
3. Enrol in the Apple Developer Program (about $99 a year per [Windows Central](#sources); confirm on Apple's site). Create the app record in App Store Connect, build and sign in Xcode, upload, and invite testers in TestFlight. To give it privately to one company, distribute it as a Custom App through Apple Business Manager; each version still goes through Apple's review ([Source](#sources)).
4. For Android, create a Play Console account and use an internal testing track. A personal account created after 13 November 2023 must run a closed test with at least 12 testers for 14 days before it can publish publicly ([Source](#sources)).
5. Fees and accounts need approval before anyone pays.

**Path C, a public listing.** Do Paths A and B, then close every row in sections B to E, in this order: connect a model (C), a public demo server with a demo login (B), the privacy policy and store data forms (D), account creation and recovery (C and E), push (C), then store assets and submission. Add multiple organizations to the data model before inviting strangers: today one database is one company. If you charge for it, read Apple's in-app purchase rules first ([Source](#sources)).

**Decisions needed before any of this starts**
1. Who is the audience: Krish's team only, or other companies?
2. Which model is connected, and is sending messages to it acceptable under the privacy policy?
3. Which legal entity publishes it? An organization account needs that entity's details; Apple has asked organizations for a D-U-N-S number (check when enrolling).
4. Who owns the privacy policy and support address?
5. Approval to spend on developer accounts.

---

## Sources

Search results of 2026-11-28. Items marked "check" came from secondary pages.

- Apple, [Offering account deletion in your app](https://developer.apple.com/support/offering-account-deletion-in-your-app) and the [5.1.1 account deletion reference](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion): apps that support account creation must offer deletion inside the app.
- Apple, [App Review Guidelines](https://developer.apple.com/app-store/review/guidelines/): demo account or demo mode for review; completeness and minimum functionality (the 4.2 rejection text itself was not available in the search, check it in the guidelines).
- Apple, [Custom Apps in Apple Business Manager](https://support.apple.com/guide/business/axm58ba3112a/web): private distribution to named organizations, and review of each version. TestFlight and unlisted distribution were not covered by the search; check Apple's pages.
- Google, [Play Console help: testing requirements for new personal developer accounts](https://support.google.com/googleplay/android-developer/answer/14151465): 12 testers, 14 days. The target-API-level rule was not confirmed; check at submission.
- Microsoft, [free developer registration for individuals](https://blogs.windows.com/windowsdeveloper/2025/09/10/free-developer-registration-for-individual-developers-on-microsoft-store/).
- Apple, [Signing your apps for Gatekeeper](https://developer.apple.com/developer-id) and [notarizing macOS software](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution): outside the Mac App Store, notarization is required with a Developer ID; the Mac App Store needs the sandbox ([summary](https://blog.xojo.com/2026/03/24/code-signing-on-macos-what-developers-need-to-know-part-3/)).
- Windows Central, [Microsoft Store drops fees for individual developers, Apple still charges $99 per year](https://www.windowscentral.com/microsoft/windows-11/microsoft-store-drops-fees-for-individual-developers-apple-still-charges-usd99-per-year) (the Apple fee, from a news site rather than Apple).
