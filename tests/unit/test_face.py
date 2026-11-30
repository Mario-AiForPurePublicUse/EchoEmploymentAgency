"""The Face Engine's server side: the generator, the checker, the portrait, and the proof that what Echo accepts the real renderer accepts.

No database and no server. Where Node is installed, the same definitions are also given to the vendored Open Bot Avatar code the browser runs.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app import face   # noqa: E402
from app.face import generator, geometry, portrait   # noqa: E402

NODE = shutil.which("node")
VALIDATE = ROOT / "face-engine" / "tests" / "node" / "validate-definitions.mjs"
GOOD = {"version": 1, "id": "tester", "name": "Tester", "body": {"path": "M20 20L80 20L80 80L20 80Z"}, "eyes": {"x": 50, "y": 50, "spacing": 16, "scale": 1}}


def upstream(definitions: list) -> list[dict]:
    """What the vendored renderer says about each definition."""
    out = subprocess.run([NODE, str(VALIDATE)], input=json.dumps(definitions), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["results"]


class Generator(unittest.TestCase):
    def test_the_random_numbers_are_the_published_splitmix64_sequence(self):
        r = generator.Rng(0)
        self.assertEqual([r.next() for _ in range(3)], [0xE220A8397B1DCDAF, 0x6E789E6AA1B965F4, 0x06C45D188009454F])

    def test_the_same_seed_always_gives_the_same_face(self):
        a, b = generator.character_from("golden-seed", 0), generator.character_from("golden-seed", 0)
        self.assertEqual(a.definition, b.definition)
        self.assertEqual((a.body_color, a.eye_color, a.depth, a.signature), (b.body_color, b.eye_color, b.depth, b.signature))

    def test_a_golden_face_does_not_drift(self):
        """If this fails the generator changed. A change to what a seed makes would change faces that exist: bump GENERATOR_REVISION and write the migration in face-engine/docs/identity.md first."""
        c = generator.character_from("golden-seed", 0)
        self.assertEqual(generator.GENERATOR_REVISION, "echo-face-gen/1")
        self.assertEqual(hashlib.sha256(json.dumps(c.definition, sort_keys=True).encode()).hexdigest()[:16], "6724e848fbf34588")
        self.assertEqual((c.family, c.body_color, c.eye_color, c.depth), ("bean", "#e76f51", "#2a1033", 5))

    def test_different_seeds_give_different_faces(self):
        paths = {generator.character_from(f"emp-{i}", 0).definition["body"]["path"] for i in range(60) if generator.character_from(f"emp-{i}", 0)}
        self.assertGreater(len(paths), 55)

    def test_every_face_passes_the_strict_check_and_uses_every_silhouette_family(self):
        made = [c for c in (generator.character_from(f"seed-{i}", 0) for i in range(500)) if c]
        self.assertGreater(len(made), 450, "almost every seed should give a face at its first attempt")
        for c in made:
            self.assertEqual(geometry.check(c.definition, strict=True), [], c.definition)
            self.assertGreaterEqual(geometry.eye_clearance(geometry.flatten(geometry.parse_path(c.definition["body"]["path"])), c.definition["eyes"]), geometry.EYE_CLEARANCE_TARGET)
        self.assertEqual({c.family for c in made}, set(generator.FAMILIES))

    def test_eyes_always_contrast_with_the_body(self):
        for name, colour in generator.PALETTE:
            best = max(generator.contrast(colour, ink) for ink in generator.INKS + generator.LIGHT_INKS)
            self.assertGreaterEqual(best, generator.MIN_EYE_CONTRAST, f"{name} has no ink that reads against it")
        for i in range(200):
            c = generator.character_from(f"contrast-{i}", 0)
            if c:
                self.assertGreaterEqual(generator.contrast(c.body_color, c.eye_color), generator.MIN_EYE_CONTRAST)

    def test_faces_made_one_after_another_are_all_distinguishable(self):
        taken, made = [], []
        for i in range(60):
            c = generator.generate(f"EMP-{i:08d}", taken)
            made.append(c)
            taken.append({"family": c.family, "body_color": c.body_color, "signature": c.signature})
        self.assertEqual(len({c.signature for c in made}), 60, "no two faces share a signature")
        for i, a in enumerate(made):
            for b in made[i + 1:]:
                self.assertTrue(a.family != b.family or generator.delta_e(a.body_color, b.body_color) >= generator.DISTINCT_DELTA_E, f"{a.signature} and {b.signature} look alike")

    def test_a_meeting_of_fifteen_has_fifteen_different_faces(self):
        taken, made = [], []
        for i in range(15):
            c = generator.generate(f"meeting-{i}", taken)
            made.append(c)
            taken.append({"family": c.family, "body_color": c.body_color, "signature": c.signature})
        self.assertEqual(len({(c.family, c.body_color) for c in made}), 15)

    def test_a_crowded_workforce_still_gets_a_face_of_its_own(self):
        """Every silhouette in every palette colour is already in use (176 faces). The next face cannot be told apart by silhouette and colour, but it is still valid and never identical."""
        taken = [{"family": f, "body_color": colour, "signature": f"{f}|taken|{name}"} for f in generator.FAMILIES for name, colour in generator.PALETTE]
        c = generator.generate("one-more", taken)
        self.assertEqual(geometry.check(c.definition, strict=True), [])
        self.assertNotIn(c.signature, {t["signature"] for t in taken})
        self.assertEqual(generator.generate("one-more", taken).definition, c.definition, "and the same crowd gives the same face")

    def test_a_face_that_looks_like_one_in_use_is_not_chosen(self):
        c = generator.character_from("clash", 0)
        taken = [{"family": c.family, "body_color": c.body_color, "signature": c.signature}]
        again = generator.generate("clash", taken)
        self.assertNotEqual(again.signature, c.signature)
        self.assertGreater(again.nonce, 0, "it moved to the next attempt rather than reusing the face")

    def test_the_generator_never_writes_anything_but_the_contract_fields(self):
        c = generator.generate("fields")
        self.assertEqual(set(c.definition), {"version", "id", "name", "body", "eyes"})
        self.assertEqual(set(c.definition["body"]), {"path"})
        self.assertEqual(set(c.definition["eyes"]), {"x", "y", "spacing", "scale"})


class Checker(unittest.TestCase):
    def refused(self, mutate, expect):
        d = json.loads(json.dumps(GOOD))
        mutate(d)
        errors = geometry.check(d, strict=False)
        self.assertTrue(any(expect in e for e in errors), f"{expect!r} not in {errors}")
        return d

    def test_the_plain_definition_is_accepted(self):
        self.assertEqual(geometry.check(GOOD, strict=False), [])

    def test_refusals_say_why(self):
        cases = [
            (lambda d: d.update(extra="x"), "unknown"),
            (lambda d: d.update(version=2), "version"),
            (lambda d: d.update(id="Has Spaces"), "id"),
            (lambda d: d.update(name="<b>x</b>"), "name"),
            (lambda d: d.update(name=""), "name"),
            (lambda d: d["body"].update(color="#ff0000"), "unknown"),
            (lambda d: d["body"].update(path="M20 20L80 20L80 80L20 80Z<script>alert(1)</script>"), "path"),
            (lambda d: d["body"].update(path="url(https://example.com/a.svg)"), "path"),
            (lambda d: d["body"].update(path="m20 20l60 0l0 60l-60 0z"), "path"),           # relative commands are not part of the contract
            (lambda d: d["body"].update(path="M20 20A30 30 0 0 1 80 20L80 80L20 80Z"), "path"),
            (lambda d: d["body"].update(path="M0 0L200 0L200 200L0 200Z"), "outside"),
            (lambda d: d["body"].update(path="M20 20L80 20L80 80L20 80"), "Z"),
            (lambda d: d["body"].update(path="M" + " L".join(f"{20 + i % 50} {20 + i % 40}" for i in range(80)) + "Z"), "limit"),
            (lambda d: d["eyes"].update(scale=3), "scale"),
            (lambda d: d["eyes"].update(spacing=1), "spacing"),
            (lambda d: d["eyes"].update(x=95), "inside"),
            (lambda d: d["eyes"].update(y=2), "inside"),
            (lambda d: d["eyes"].update(extra=1), "unknown"),
            (lambda d: d.pop("eyes"), "eyes"),
            (lambda d: d.update(body="M0 0Z"), "body"),
        ]
        for mutate, expect in cases:
            with self.subTest(expect=expect):
                self.refused(mutate, expect)

    def test_a_definition_that_is_not_an_object_is_refused(self):
        for value in (None, [], "x", 5, [GOOD]):
            self.assertTrue(geometry.check(value, strict=False))

    def test_strict_adds_room_for_the_eyes_to_move(self):
        tight = json.loads(json.dumps(GOOD))
        tight["body"]["path"] = "M30 30L70 30L70 70L30 70Z"
        tight["eyes"] = {"x": 50, "y": 38, "spacing": 16, "scale": 1}      # 2.5 units from the top edge: inside the renderer's margin, short of Echo's
        self.assertEqual(geometry.check(tight, strict=False), [], "the renderer's own rules accept it")
        self.assertTrue(any("room" in e or "reach" in e or "clearance" in e for e in geometry.check(tight, strict=True)), geometry.check(tight, strict=True))


class Portrait(unittest.TestCase):
    def test_the_portrait_is_plain_svg_with_nothing_that_can_run(self):
        svg = portrait.portrait_svg(GOOD, "#ff6a1a", "#151515")
        root = ET.fromstring(svg)
        tags = {el.tag.split("}")[1] for el in root.iter()}
        self.assertEqual(tags, {"svg", "path", "g", "rect"})
        for el in root.iter():
            for attr in el.attrib:
                self.assertFalse(attr.lower().startswith("on") or "href" in attr.lower(), attr)
        self.assertNotIn("<script", svg.lower())
        self.assertNotIn("javascript:", svg.lower())

    def test_the_portrait_is_the_same_every_time(self):
        self.assertEqual(portrait.portrait_svg(GOOD, "#ff6a1a", "#151515"), portrait.portrait_svg(GOOD, "#ff6a1a", "#151515"))

    def test_a_bad_colour_or_definition_never_becomes_an_image(self):
        for body in ("red", "#FF0000", "#ff0", "url(#x)", "#ff6a1a;fill:red", None, 5):
            with self.assertRaises(ValueError, msg=repr(body)):
                portrait.portrait_svg(GOOD, body, "#151515")
        with self.assertRaises(ValueError):
            portrait.portrait_svg({**GOOD, "extra": 1}, "#ff6a1a", "#151515")

    def test_a_name_is_escaped(self):
        svg = portrait.portrait_svg({**GOOD, "name": 'A "quoted" & odd'}, "#ff6a1a", "#151515")
        ET.fromstring(svg)
        self.assertIn("&quot;quoted&quot; &amp; odd", svg)

    def test_the_still_shows_the_same_eyes_the_renderer_places(self):
        root = ET.fromstring(portrait.portrait_svg(GOOD, "#ff6a1a", "#151515"))
        rects = [e for e in root.iter() if e.tag.endswith("rect")]
        centres = sorted(float(r.get("x")) + float(r.get("width")) / 2 for r in rects)
        self.assertEqual(centres, [GOOD["eyes"]["x"] - 8, GOOD["eyes"]["x"] + 8])


@unittest.skipUnless(NODE, "Node is not installed, so the vendored renderer cannot be run")
class AgainstTheRealRenderer(unittest.TestCase):
    """Echo's checker must never accept what the renderer refuses; the other way round is fine, because Echo is stricter."""

    def test_every_face_the_generator_makes_is_accepted_and_drawn_by_the_renderer(self):
        made = [c.definition for c in (generator.character_from(f"cross-{i}", 0) for i in range(300)) if c]
        results = upstream(made)
        refused = [(i, r["errors"]) for i, r in enumerate(results) if not r["ok"] or not r["svg"]]
        self.assertEqual(refused, [])

    def test_whatever_the_renderer_refuses_echo_refuses_too(self):
        base = generator.character_from("mutate", 0).definition
        mutants = []
        for dx in (0, 7, 30, 60, 95):
            for dy in (0, 9, 40, 90):
                m = json.loads(json.dumps(base)); m["eyes"]["x"], m["eyes"]["y"] = dx, dy; mutants.append(m)
        for scale in (0.1, 0.5, 0.6, 1.8, 2.5, 9):
            m = json.loads(json.dumps(base)); m["eyes"]["scale"] = scale; mutants.append(m)
        for spacing in (0, 2, 8, 44, 90):
            m = json.loads(json.dumps(base)); m["eyes"]["spacing"] = spacing; mutants.append(m)
        for path in ("M0 0L100 0L100 100L0 100Z", "M45 45L55 45L55 55L45 55Z", "M20 20L80 20L80 80Z", "M20 20L80 20L80 80L20 80", "M20 20Q50 5 80 20L80 80L20 80Z"):
            m = json.loads(json.dumps(base)); m["body"]["path"] = path; mutants.append(m)
        results = upstream(mutants)
        for m, r in zip(mutants, results):
            if not r["ok"]:
                self.assertTrue(geometry.check(m, strict=False), f"the renderer refused {m} ({r['errors']}) but Echo accepted it")
        self.assertTrue(any(not r["ok"] for r in results), "the mutations should include some the renderer refuses")


class Versions(unittest.TestCase):
    def test_the_engine_version_is_written_in_one_place_and_matches_the_file(self):
        self.assertEqual((ROOT / "face-engine" / "VERSION").read_text().strip(), face.VERSION)

    def test_the_vendored_renderer_is_the_one_the_hashes_name(self):
        base = ROOT / "face-engine" / "web" / "vendor" / "open-bot-avatar"
        lines = [(d, n.removeprefix("./")) for d, n in (l.split("  ", 1) for l in (base / "SHA256SUMS").read_text().splitlines() if l.strip())]
        self.assertGreater(len(lines), 30)
        for digest, name in lines:
            self.assertEqual(hashlib.sha256((base / name).read_bytes()).hexdigest(), digest, f"{name} is not what was pinned")
        on_disk = {str(p.relative_to(base)) for p in base.rglob("*.js")}
        self.assertEqual(on_disk, {n for _, n in lines}, "a file was added to or removed from the vendored renderer")
        self.assertIn("Dominik Scholz", (base / "LICENSE").read_text())


if __name__ == "__main__":
    unittest.main()
