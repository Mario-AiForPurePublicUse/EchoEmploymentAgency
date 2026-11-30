"""The installable app: identity, what is cached, what happens when an old copy of the page meets a newer server, and what is forgotten on sign-out.

Browser behaviour here is checked two ways: static checks of the files, and the page's own api.js run under Node with a fake browser (when Node is installed). Neither is a physical
phone or an installed app: that distinction is stated in the audit, and nothing here claims it.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from fastapi.testclient import TestClient
from helpers import fresh_database, sign_in, start_app

from app.core import config
from app.main import app

FE = config.FRONTEND_DIR
NODE = shutil.which("node")


class Identity(unittest.TestCase):
    def test_the_manifest_gives_the_app_a_stable_identity_and_standalone_install(self):
        m = json.loads((FE / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual((m["id"], m["name"], m["short_name"], m["display"], m["scope"], m["start_url"]), ("./", "Echo Employment Agency", "Echo", "standalone", "./", "./"))
        sizes = {(i["sizes"], i["purpose"]) for i in m["icons"]}
        self.assertTrue({("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes)
        for icon in m["icons"]:
            self.assertTrue((FE / icon["src"]).exists(), icon["src"])
        self.assertRegex(m["theme_color"], r"^#[0-9A-Fa-f]{6}$")
        self.assertIn('rel="manifest"', (FE / "index.html").read_text(encoding="utf-8"))

    def test_the_service_worker_keeps_only_static_files_of_this_site_and_never_the_api(self):
        sw = (FE / "sw.js").read_text(encoding="utf-8")
        self.assertIn('url.pathname.startsWith("/api/")', sw)                                         # every API call, and so every WebSocket upgrade, goes straight to the network
        self.assertIn('event.request.method !== "GET"', sw)
        self.assertIn("url.origin !== self.location.origin", sw)
        self.assertIn('reply.type === "basic"', sw)                                                    # only same-origin, non-opaque replies are kept
        self.assertEqual(sw.count('"/api/"'), 1)                                                       # the only API path the worker names is the one it refuses to touch
        assets = re.findall(r'"([^"]+)"', sw[sw.index("const ASSETS"):sw.index("];", sw.index("const ASSETS"))])
        self.assertIn("js/rtc.js", assets)
        self.assertFalse([a for a in assets if a.startswith("api") or "private" in a])
        self.assertIn('names.filter(n => n.startsWith("echo-static-") && n !== CACHE)', sw)            # a new build removes the old cache

    def test_the_page_says_it_is_offline_and_that_nothing_is_saved(self):
        shell = (FE / "js" / "shell.js").read_text(encoding="utf-8")
        self.assertIn("Echo cannot be reached. What you see may be out of date, and nothing you do will be saved until it is back.", shell)

    def test_a_denied_microphone_is_explained_not_ignored(self):
        call = (FE / "js" / "call.js").read_text(encoding="utf-8")
        self.assertIn("NotAllowedError", call)
        self.assertIn("The ${what} was blocked. Allow it for this page in the browser's address bar", call)


class Compatibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.starter = start_app()
        cls.krish = sign_in()

    @classmethod
    def tearDownClass(cls):
        cls.starter.__exit__(None, None, None)

    def test_a_page_written_for_another_api_level_is_refused_clearly_and_never_half_answered(self):
        old = self.krish.get("/api/people", headers={"X-Echo-Client": "0"})
        self.assertEqual(old.status_code, 426)
        self.assertEqual(old.json()["code"], "client_out_of_date")
        self.assertIn("out of date", old.json()["detail"])
        self.assertEqual(self.krish.post("/api/tasks", json={"title": "x"}, headers={"X-Echo-Client": "99"}).status_code, 426)      # nothing was changed
        self.assertEqual(self.krish.get("/api/people", headers={"X-Echo-Client": config.API_COMPAT}).status_code, 200)
        self.assertEqual(self.krish.get("/api/people").status_code, 200)                                # a script with no header is not a page
        self.assertEqual(self.krish.get("/api/people").headers["x-echo-api"], config.API_COMPAT)        # every answer says its level
        self.assertEqual(TestClient(app).get("/api/version", headers={"X-Echo-Client": "0"}).status_code, 426)            # even before sign-in

    def test_the_page_sends_the_level_this_server_has(self):
        api = (FE / "js" / "api.js").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'export const API_LEVEL = "([^"]+)"', api).group(1), config.API_COMPAT)
        self.assertIn('"X-Echo-Client": API_LEVEL', api)
        for name in ("main.js", "shell.js", "settings.js", "api.js"):
            self.assertIn("forgetThisSession", (FE / "js" / name).read_text(encoding="utf-8"), name)
        self.assertNotIn("caches", (FE / "js" / "api.js").read_text(encoding="utf-8"))                    # the page never writes an answer into Cache Storage; session.js only deletes


@unittest.skipUnless(NODE, "Node is not installed, so the page's own code cannot be run here")
class PageCode(unittest.TestCase):
    """The page's api.js, run for real under Node with a pretend browser."""

    def run_node(self, body: str) -> dict:
        script = f"""
        import {{ pathToFileURL }} from "node:url";
        const store = new Map(Object.entries({{ "eea.appearance": "dark", "eea.panel": "chat", "eea.draft": "private words", "other": "x" }}));
        globalThis.localStorage = {{ getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k), get length() {{ return store.size; }} }};
        Object.defineProperty(globalThis.localStorage, "keys", {{ value: () => [...store.keys()] }});
        const origKeys = Object.keys; Object.keys = o => o === globalThis.localStorage ? [...store.keys()] : origKeys(o);
        const caches = new Map([["echo-static-1", 1], ["echo-static-2", 1], ["someone-elses", 1]]);
        globalThis.window = Object.assign(new EventTarget(), {{ caches: {{ keys: async () => [...caches.keys()], delete: async n => caches.delete(n) }} }});
        globalThis.caches = window.caches;
        globalThis.sessionStorage = {{ clear() {{ store.set("session-cleared", "1"); }} }};
        const events = []; for (const n of ["echo:outdated", "echo:signedout", "echo:offline", "echo:online"]) window.addEventListener(n, () => events.push(n));
        const seen = [];
        globalThis.fetch = async (url, init) => {{ seen.push(init.headers); return {{ ok: STATUS === 200, status: STATUS, statusText: "x", json: async () => ({{ detail: "from the server" }}) }}; }};
        let STATUS = 200;
        const mod = await import(pathToFileURL(process.argv[2]).href);
        const session = await import(pathToFileURL(process.argv[3]).href);
        {body}
        console.log(JSON.stringify(out));
        """
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / "run.mjs"
            path.write_text(script, encoding="utf-8")
            result = subprocess.run([NODE, str(path), str(FE / "js" / "api.js"), str(FE / "js" / "session.js")], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr[-800:])
            return json.loads(result.stdout.strip().splitlines()[-1])

    def test_every_request_names_its_api_level(self):
        out = self.run_node('await mod.api("/people"); const out = { headers: seen[0] };')
        self.assertEqual(out["headers"]["X-Echo-Client"], config.API_COMPAT)

    def test_an_out_of_date_answer_clears_what_this_device_kept_and_asks_for_a_reload(self):
        out = self.run_node('''STATUS = 426; let message = ""; try { await mod.api("/people"); } catch (e) { message = e.message; }
            const out = { message, events, store: [...store.keys()].sort(), caches: [...caches.keys()] };''')
        self.assertEqual(out["events"].count("echo:outdated"), 1)
        self.assertEqual(out["message"], "from the server")
        self.assertEqual(out["caches"], ["someone-elses"])                                              # only Echo's own saved copies, not another app's on the same origin
        self.assertNotIn("eea.draft", out["store"])
        self.assertNotIn("eea.panel", out["store"])
        self.assertIn("eea.appearance", out["store"])                                                   # a taste, not data
        self.assertIn("other", out["store"])

    def test_signing_out_forgets_the_session_the_same_way(self):
        out = self.run_node('''await session.forgetThisSession(); const out = { store: [...store.keys()].sort(), caches: [...caches.keys()] };''')
        self.assertEqual(out["caches"], ["someone-elses"])
        self.assertEqual([k for k in out["store"] if k.startswith("eea.")], ["eea.appearance"])


if __name__ == "__main__":
    unittest.main()
