"""The front end's files: the installable app (manifest, service worker, icons), that every script imports something that exists, and that the new screens are wired in.
No browser is needed: these check the files and what the server says about them."""
import json
import re
import unittest
from pathlib import Path

from helpers import sign_in, start_app

FE = Path(__file__).resolve().parents[2] / "frontend"


def setUpModule():
    global starter, krish
    starter = start_app()
    krish = sign_in()


def tearDownModule():
    starter.__exit__(None, None, None)


class InstallableApp(unittest.TestCase):
    def test_the_manifest_describes_a_standalone_app_with_icons_that_exist(self):
        m = json.loads((FE / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual((m["name"], m["display"], m["start_url"], m["scope"]), ("Echo Employment Agency", "standalone", "./", "./"))
        self.assertTrue({"any", "maskable"} <= {i["purpose"] for i in m["icons"]})
        for icon in m["icons"]:
            self.assertTrue((FE / icon["src"]).read_bytes().startswith(b"\x89PNG"), icon["src"])
        self.assertTrue((FE / "icons/apple-touch-icon.png").exists())
        self.assertIn('rel="manifest"', (FE / "index.html").read_text(encoding="utf-8"))

    def test_the_service_worker_lists_exactly_the_files_the_page_needs_and_never_touches_the_api(self):
        sw = (FE / "sw.js").read_text(encoding="utf-8")
        listed = set(re.findall(r'"([^"]+)"', sw.split("const ASSETS = [")[1].split("];")[0]))
        wanted = {"./", "index.html", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png"} | {f"css/{p.name}" for p in (FE / "css").glob("*.css")} | {f"js/{p.name}" for p in (FE / "js").glob("*.js")}
        self.assertEqual(listed, wanted)                                       # a new script that is not in the list would be missing when offline
        for path in listed - {"./"}:
            self.assertTrue((FE / path).exists(), path)
        self.assertIn('url.pathname.startsWith("/api/")', sw)                  # every API call goes straight to the network
        self.assertIn('event.request.method !== "GET"', sw)
        self.assertNotIn("caches.put(\"/api", sw)
        self.assertIn("reply.ok && reply.type === \"basic\"", sw)              # only good, same-site answers are kept

    def test_the_server_serves_them_with_the_right_types_and_the_worker_is_not_cached_by_the_browser(self):
        for path, kind in (("/manifest.webmanifest", "application/manifest+json"), ("/sw.js", "javascript"), ("/icons/icon-192.png", "image/png")):
            r = krish.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn(kind, r.headers["content-type"], path)
            self.assertEqual(r.headers["cache-control"], "no-cache", path)


class Scripts(unittest.TestCase):
    def test_every_import_points_at_a_file_that_exists(self):
        for js in (FE / "js").glob("*.js"):
            for target in re.findall(r'from "\./([\w.-]+)"', js.read_text(encoding="utf-8")):
                self.assertTrue((FE / "js" / target).exists(), f"{js.name} imports ./{target}")

    def test_the_new_screens_are_wired_into_the_menu_and_the_router(self):
        shell = (FE / "js/shell.js").read_text(encoding="utf-8")
        for name in ("product", "admin"):
            self.assertIn(f"import * as {name}", shell)
        self.assertIn("product, admin }", shell)
        self.assertIn('S.products.map(p => [`product/${p.id}`', shell)             # every product gets a tab
        self.assertIn('"infrastructure"', shell)                                    # Administration only for accounts that may use it
        self.assertIn("Alt", shell)

    def test_the_wizard_saves_a_draft_and_names_activation_as_off(self):
        wizard = (FE / "js/onboard.js").read_text(encoding="utf-8")
        self.assertIn("Save as Draft", wizard)
        self.assertIn("Activation is switched off in this release", wizard)
        self.assertNotIn('lifecycle", { method', wizard)                            # the wizard never moves an employee beyond Draft

    def test_no_script_writes_a_secret_into_the_page_or_the_cache(self):
        for js in (FE / "js").glob("*.js"):
            text = js.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"localStorage\.setItem\([^)]*(token|password|secret)", js.name)
        self.assertNotIn("caches", (FE / "js/api.js").read_text(encoding="utf-8"))

    def test_the_support_screen_asks_for_release_evidence_before_marking_released(self):
        support = (FE / "js/support.js").read_text(encoding="utf-8")
        self.assertIn("recorded as distributed", support) if False else self.assertIn("Record the release as distributed first", support)
        self.assertIn("release_id", support)


class Vocabulary(unittest.TestCase):
    def test_the_screens_get_their_lists_from_the_server(self):
        v = krish.get("/api/people").json()["vocabulary"]
        for key in ("lifecycle", "tools", "workload", "notification_kinds", "product_status", "status_kinds", "platforms", "provider_kinds", "qualification_tests", "never_granted"):
            self.assertIn(key, v)
        self.assertEqual(v["lifecycle"]["awaiting_qualification"], "Awaiting Qualification")
        people = krish.get("/api/people").json()["items"]
        self.assertTrue(all("lifecycle" in p for p in people))
        self.assertEqual(next(p for p in people if p["id"] == "claude-krish")["lifecycle"], "approved")
        self.assertEqual(next(p for p in people if p["id"] == "krish")["lifecycle"], "active")


if __name__ == "__main__":
    unittest.main()
