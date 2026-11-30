# Install and run, Mac and Windows

## What is needed

The Face Engine adds no program and no service. It needs what Echo needs, and a browser that supports ES modules and canvas (current Chrome, Edge, Safari and Firefox do). WebGL2 is optional: it is used only for the glass and fluffy materials.

Node is **not** needed to run Echo or the faces. It is needed only for `node --test face-engine/tests/node` and the scripts in `face-engine/scripts`.

## Mac

1. Get the files (`git pull`, or copy the folder). `face-engine/` must sit beside `frontend/` and `backend/`: Echo serves the browser files from it, and an install without it stops at start with `Directory ... face-engine/web does not exist`.
2. Stop Echo if it is running, and **take a backup** with the version you are running: see [backup and recovery](../../docs/runbooks/backup-recovery.md). The first start on 4.2.0 adds three tables to the database (see below).
3. Double-click `Echo.command` as usual.
4. Sign in. Open *Administration, Employees, Manage*, and find *Visual Appearance* in the employee's card. An employee that existed before this version has a **proposed** face; their picture is unchanged until you press *Approve This Face*.
5. For the Companion, open `http://127.0.0.1:8770/face/companion.html` (use the address you normally use for Echo; over Tailscale it is the same address with `/face/companion.html`).

## Windows

The steps are the same, with `Echo.bat` in place of `Echo.command`. **This has not been run on a Windows computer.** Nothing in the Face Engine is platform specific (paths use `pathlib`, the server sends `.js` as `text/javascript` whatever the registry says, and the renderer is plain browser code), and the Windows build runs the same tests. After the first start on Windows:

```bash
.venv\Scripts\python.exe -m unittest tests.unit.test_face
node face-engine\scripts\verify-vendor.mjs
```

The second line needs Node and checks that git did not change a byte of the renderer (`.gitattributes` forbids it). Then open the Companion, press *Play the Synthetic Audio Test*, and see the face speak.

## What changes in the database

Nothing is removed or rewritten. At start, Echo creates three tables if they are missing (`visual_identities`, `visual_history`, `visual_prefs`; the schema version stays 5) and gives every employee that has no face a **proposed** one, recorded in the activity log. A database made by 4.2.0 still opens in 4.1.0, which ignores the extra tables. To go back: stop Echo and restore the backup you took.

## Offline use

Everything the faces need is served by Echo itself: the engine, the renderer and the stylesheet. Nothing is fetched from a CDN, a gallery or an editor, and the Companion page is served with a content security policy that allows this server and a model on the same computer, and nothing else. Echo's own installed-app cache (the service worker) keeps the Echo pages for offline opening as before; the face files are kept as they are used.

## Rebuilding the vendored renderer

Only needed to upgrade Open Bot Avatar. Do this outside the repository.

```bash
git clone https://github.com/DominikScholz/open-bot-avatar.git
cd open-bot-avatar
git checkout e10afe49d46da8ffcc6545f5d6e8ba1de4ea8c5d            # or the new revision you chose
npx --yes pnpm@12.16.1 install --frozen-lockfile --ignore-scripts
npx --yes pnpm@12.16.1 --filter open-bot-avatar build
```

Read the lockfile for install scripts first (there were none at the pinned revision). Then copy the `.js` files from `packages/core/dist` into `face-engine/web/vendor/open-bot-avatar/` (the same relative paths; no `.d.ts`, no `.map`), copy the project's `LICENSE`, regenerate `SHA256SUMS` (`shasum -a 256` over `./**/*.js`, paths beginning `./`), update the revision in `docs/upstream.md` and in `backend/app/face/__init__.py`, run every test, and add a changelog entry. Check each custom state in `states.js` against the new `Pose` fields: they are experimental upstream.

## Starting a scratch copy to look at it

Never point a test server at `data/echo.sqlite3`. Use a database of its own:

```bash
export ECHO_DB=/tmp/echo-faces.sqlite3 ECHO_WORKER=0
.venv/bin/python -c "import sys; sys.path.insert(0,'backend'); from app.db.session import init_db, connect; from app.services import account_service; init_db(); c=connect().__enter__(); account_service.set_password(c, 'krish', 'a test password'); c.commit()"
.venv/bin/python -m uvicorn app.main:app --app-dir backend --port 8794
```
