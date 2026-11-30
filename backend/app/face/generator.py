"""Making a character: curated silhouettes, a curated palette, and the checks in geometry.py. No model, no network, no randomness that is not reproducible.

A character is a body outline and an eye pair (the renderer's definition) plus how it is dressed (body colour, eye colour, depth, a preferred material). The generator picks from a short list of
silhouette FAMILIES (each a parametric shape that is always a closed, simple outline), draws the parameters from a seeded generator inside ranges that keep the shape recognizable, places the eyes
where the body has room (trying positions until the strict check passes), and dresses it from a palette where the eye colour always contrasts with the body. The same seed gives the same
character on every computer and every Python version (the generator is SplitMix64, not `random`).

`generate(seed, taken)` also refuses to look like a character already in use: a character is distinguishable from another if its silhouette family differs, or its body colour is far enough away
(CIE76 distance), and the exact combination of family, eye layout and colour is never repeated. `taken` is the list of those already assigned.
"""
import functools
import hashlib
import math
from dataclasses import dataclass

from app.face import geometry as geo

MASK = (1 << 64) - 1
# The corners of a hexagon as exact constants (cosine and sine of 0, 60, ... 300 degrees). The generator must give the same face on every computer, and the C library's own cos and sin may differ in
# their last bit from one system to another, so no library function that does is used to make a face.
_S = 0.8660254037844386
HEX_UNIT = ((1.0, 0.0), (0.5, _S), (-0.5, _S), (-1.0, 0.0), (-0.5, -_S), (0.5, -_S))
FAMILIES = ("pebble", "egg", "bean", "rounded-square", "capsule", "bucket", "hexagon", "house", "shield", "droplet", "dome")
LABELS = {"pebble": "Pebble", "egg": "Egg", "bean": "Bean", "rounded-square": "Cushion", "capsule": "Capsule", "bucket": "Bucket", "hexagon": "Nut", "house": "House", "shield": "Shield",
          "droplet": "Droplet", "dome": "Dome"}
# Where the face sits, as fractions of the body's height from its top, and how wide the pair may be as fractions of its width. Per family, so a droplet's face is in its round part.
FACE_Y = {"pebble": (0.38, 0.55), "egg": (0.42, 0.58), "bean": (0.36, 0.52), "rounded-square": (0.36, 0.52), "capsule": (0.4, 0.56), "bucket": (0.36, 0.52), "hexagon": (0.4, 0.55),
          "house": (0.5, 0.68), "shield": (0.36, 0.52), "droplet": (0.58, 0.72), "dome": (0.5, 0.66)}
# Approachable, saturated, readable at 28 px on a light or dark page. Name, then hex.
PALETTE = (("Tangerine", "#ff6a1a"), ("Cobalt", "#1f7cf2"), ("Meadow", "#1fbf68"), ("Amber", "#f8a01c"), ("Violet", "#8b5cf6"), ("Rose", "#ec4899"), ("Lagoon", "#14b3a5"), ("Cherry", "#e5484d"),
           ("Sky", "#3a9bdc"), ("Lime", "#8ac926"), ("Plum", "#9d4edd"), ("Coral", "#ff7f50"), ("Mint", "#2ec4b6"), ("Sunflower", "#ffca3a"), ("Indigo", "#4f5bd5"), ("Clay", "#e76f51"))
INKS = ("#151515", "#1b2a41", "#2b1d16", "#102a2a", "#2a1033")
LIGHT_INKS = ("#fff7e6", "#f3f9ff")
GENERATOR_REVISION = "echo-face-gen/1"
DISTINCT_DELTA_E = 25.0
MIN_EYE_CONTRAST = 3.0


class Rng:
    """SplitMix64: small, fast, and identical everywhere."""

    def __init__(self, seed: int):
        self.s = seed & MASK

    def next(self) -> int:
        self.s = (self.s + 0x9E3779B97F4A7C15) & MASK
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def random(self) -> float:
        return (self.next() >> 11) / float(1 << 53)

    def uniform(self, a: float, b: float) -> float:
        return a + (b - a) * self.random()

    def choice(self, seq):
        return seq[self.next() % len(seq)]

    def weighted(self, pairs):
        total = sum(w for _, w in pairs)
        r = self.random() * total
        for v, w in pairs:
            r -= w
            if r < 0:
                return v
        return pairs[-1][0]


def fmt(x: float) -> str:
    s = f"{x:.1f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _path(*parts: tuple) -> str:
    out = []
    for cmd, *nums in parts:
        out.append(cmd + " ".join(fmt(n) for n in nums))
    return "".join(out)


def blob(cx, cy, rl, rr, ryt, ryb, off=0.0, skew=0.0) -> str:
    """Four cubic curves round an extreme point on each side. `off` moves the widest points down (an egg), `skew` slides the top sideways (a leaning pebble)."""
    k = 0.5523
    top, bot = (cx + skew, cy - ryt), (cx, cy + ryb)
    right, left = (cx + rr, cy + off), (cx - rl, cy + off)
    return _path(("M", *top),
                 ("C", top[0] + k * rr, top[1], right[0], right[1] - k * (ryt + off), *right),
                 ("C", right[0], right[1] + k * (ryb - off), bot[0] + k * rr, bot[1], *bot),
                 ("C", bot[0] - k * rl, bot[1], left[0], left[1] + k * (ryb - off), *left),
                 ("C", left[0], left[1] - k * (ryt + off), top[0] - k * rl, top[1], *top), ("Z",))


def _length(a, b) -> float:
    """Distance by plain arithmetic and a correctly rounded square root, which every IEEE 754 computer does identically."""
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def rounded_polygon(pts, radius) -> str:
    """A polygon whose corners are rounded by quadratic curves. `radius` is one number or one per corner."""
    n = len(pts)
    radii = radius if isinstance(radius, (list, tuple)) else [radius] * n
    segs = []
    for i in range(n):
        p, v, q = pts[i - 1], pts[i], pts[(i + 1) % n]
        lp, lq = _length(p, v), _length(q, v)
        t1, t2 = min(radii[i] / lp, 0.5), min(radii[i] / lq, 0.5)
        a = (v[0] + (p[0] - v[0]) * t1, v[1] + (p[1] - v[1]) * t1)
        b = (v[0] + (q[0] - v[0]) * t2, v[1] + (q[1] - v[1]) * t2)
        segs.append((a, v, b))
    parts = [("M", *segs[0][0])]
    for i, (a, v, b) in enumerate(segs):
        if i:
            parts.append(("L", *a))
        parts.append(("Q", *v, *b))
    parts.append(("L", *segs[1][0]) if False else ("Z",))
    return _path(*parts)


def make_body(family: str, r: Rng) -> str:
    cx = 50 + r.uniform(-2, 2)
    if family == "pebble":
        return blob(cx, 52 + r.uniform(-2, 2), r.uniform(27, 36), r.uniform(27, 36), r.uniform(25, 33), r.uniform(25, 33), skew=r.uniform(-4, 4))
    if family == "egg":
        return blob(cx, 50, r.uniform(26, 33), r.uniform(26, 33), r.uniform(30, 36), r.uniform(26, 32), off=r.uniform(3, 9), skew=r.uniform(-2, 2))
    if family == "bean":
        return blob(cx, 52, r.uniform(30, 38), r.uniform(26, 34), r.uniform(21, 27), r.uniform(25, 31), off=r.uniform(-2, 3), skew=r.uniform(-8, 8))
    if family == "rounded-square":
        w, h, rad = r.uniform(58, 74), r.uniform(54, 70), r.uniform(10, 22)
        return rounded_polygon([(cx - w / 2, 50 - h / 2), (cx + w / 2, 50 - h / 2), (cx + w / 2, 50 + h / 2), (cx - w / 2, 50 + h / 2)], rad)
    if family == "capsule":
        w, h = r.uniform(66, 82), r.uniform(42, 54)
        return rounded_polygon([(cx - w / 2, 50 - h / 2), (cx + w / 2, 50 - h / 2), (cx + w / 2, 50 + h / 2), (cx - w / 2, 50 + h / 2)], h / 2 - 0.6)
    if family == "bucket":
        top, bottom, h = r.uniform(62, 74), r.uniform(44, 56), r.uniform(52, 64)
        if r.random() < 0.4:
            top, bottom = bottom, top
        rad = r.uniform(7, 13)
        return rounded_polygon([(cx - top / 2, 50 - h / 2), (cx + top / 2, 50 - h / 2), (cx + bottom / 2, 50 + h / 2), (cx - bottom / 2, 50 + h / 2)], rad)
    if family == "hexagon":
        rx, ry = r.uniform(32, 40), r.uniform(28, 36)
        pts = [(cx + rx * c, 50 + ry * sn) for c, sn in HEX_UNIT]
        return rounded_polygon(pts, r.uniform(8, 14))
    if family == "house":
        w, wall, roof = r.uniform(56, 68), r.uniform(34, 42), r.uniform(15, 22)
        top = 50 - (wall + roof) / 2
        return rounded_polygon([(cx, top), (cx + w / 2, top + roof), (cx + w / 2, top + roof + wall), (cx - w / 2, top + roof + wall), (cx - w / 2, top + roof)],
                               [r.uniform(6, 10), r.uniform(8, 13), r.uniform(8, 13), r.uniform(8, 13), r.uniform(8, 13)])
    if family == "shield":
        w, h, tip = r.uniform(60, 72), r.uniform(60, 72), r.uniform(20, 28)
        top = 50 - h / 2
        return rounded_polygon([(cx - w / 2, top), (cx + w / 2, top), (cx + w / 2, top + h - tip), (cx, top + h), (cx - w / 2, top + h - tip)], [r.uniform(8, 13), r.uniform(8, 13), 10, 6, 10])
    if family == "droplet":
        rad, tip = r.uniform(26, 32), r.uniform(16, 24)
        cy = 56 + r.uniform(-1, 3)
        top, k = cy - rad - tip, 0.5523
        return _path(("M", cx, top), ("C", cx + 5, top + tip * 0.9, cx + rad, cy - rad * 0.9, cx + rad, cy), ("C", cx + rad, cy + k * rad, cx + k * rad, cy + rad, cx, cy + rad),
                     ("C", cx - k * rad, cy + rad, cx - rad, cy + k * rad, cx - rad, cy), ("C", cx - rad, cy - rad * 0.9, cx - 5, top + tip * 0.9, cx, top), ("Z",))
    if family == "dome":
        rx, ry, flat = r.uniform(34, 42), r.uniform(30, 38), r.uniform(10, 16)
        k = 0.5523
        top, base = 50 - ry, 50 + flat
        rad = r.uniform(5, 9)
        return _path(("M", cx, top), ("C", cx + k * rx, top, cx + rx, 50 - k * ry, cx + rx, 50), ("L", cx + rx, base - rad), ("Q", cx + rx, base, cx + rx - rad, base), ("L", cx - rx + rad, base),
                     ("Q", cx - rx, base, cx - rx, base - rad), ("L", cx - rx, 50), ("C", cx - rx, 50 - k * ry, cx - k * rx, top, cx, top), ("Z",))
    raise ValueError(f"no such family: {family}")


def _lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_: str) -> float:
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def eye_inks(body: str) -> tuple[str, ...]:
    """The eye colours that read against this body. The eyes are large graphic shapes, so the bar is WCAG's 3:1 for graphical objects; when no ink reaches it (it never does for a palette entry,
    which test_face checks) the best one is used rather than none."""
    ok = tuple(i for i in INKS + LIGHT_INKS if contrast(body, i) >= MIN_EYE_CONTRAST)
    return ok or (max(INKS + LIGHT_INKS, key=lambda i: contrast(body, i)),)


@functools.lru_cache(maxsize=256)
def lab(hex_: str) -> tuple[float, float, float]:
    r, g, b = (_lin(int(hex_[i:i + 2], 16)) for i in (1, 3, 5))
    x, y, z = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b, (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(a: str, b: str) -> float:
    la, lb = lab(a), lab(b)
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(la, lb)))


@dataclass
class Character:
    definition: dict
    family: str
    body_color: str
    color_name: str
    eye_color: str
    material: str
    depth: int
    seed: str
    nonce: int
    signature: str
    clearance: float


def _eyes(path: str, family: str, r: Rng) -> dict | None:
    polys = geo.flatten(geo.parse_path(path))
    x0, y0, x1, y1 = geo.bounds(polys)
    w, h = x1 - x0, y1 - y0
    lo, hi = FACE_Y[family]
    for attempt in range(60):
        scale = r.uniform(0.95, 1.4) if attempt < 40 else r.uniform(0.8, 1.0)
        spacing = max(geo.EYE_W * scale * 1.75 + 0.5, r.uniform(0.2, 0.32) * w)
        eyes = {"x": round((x0 + x1) / 2 + r.uniform(-0.04, 0.04) * w, 1), "y": round(y0 + r.uniform(lo, hi) * h, 1), "spacing": round(min(spacing, 40), 1), "scale": round(scale, 2)}
        if geo.eyes_fit(polys, eyes, 0, 0, geo.EYE_CLEARANCE_TARGET + 0.5, True):
            return eyes
    return None


def character_from(seed_text: str, nonce: int) -> Character | None:
    h = hashlib.sha256(f"echo-face-v1|{seed_text}|{nonce}".encode()).digest()
    r = Rng(int.from_bytes(h[:8], "big"))
    family = r.choice(FAMILIES)
    path = make_body(family, r)
    try:
        eyes = _eyes(path, family, r)
    except geo.PathError:
        return None
    if eyes is None:
        return None
    name, color = r.choice(PALETTE)
    ink = r.choice(eye_inks(color))
    cid = "echo-face-" + h[8:13].hex()
    defn = {"version": 1, "id": cid, "name": LABELS[family], "body": {"path": path}, "eyes": eyes}
    if geo.check(defn, strict=True):
        return None
    polys = geo.flatten(geo.parse_path(path))
    signature = f"{family}|{eyes['scale']:.2f}|{round(eyes['spacing'] / 2) * 2}|{name}"
    return Character(defn, family, color, name, ink, "flat", r.choice((4, 5, 6, 7, 8)), h[:8].hex(), nonce, signature, geo.eye_clearance(polys, eyes))


def distinguishable(a: Character, b_family: str, b_color: str, b_signature: str, delta: float = DISTINCT_DELTA_E) -> bool:
    if a.signature == b_signature:
        return False
    return a.family != b_family or delta_e(a.body_color, b_color) >= delta


# How alike two faces may look, loosest last. The first ~100 faces differ in silhouette or by a clear colour step (CIE76 25); a larger workforce is given faces that are still never identical
# but may share a silhouette in nearby colours (16, then 9), and past about 170 (every silhouette in every palette colour) in the same colour, differing only in the eyes (0). The tier a face
# was made at follows from the order faces were made in, so it is not stored: the stored seed and nonce are enough to make the same face again.
TIERS = (DISTINCT_DELTA_E, 16.0, 9.0, 0.0)
TRIES = 60


def generate(seed_text: str, taken: list[dict] | None = None, first_nonce: int = 0) -> Character:
    """A valid character for this seed that is not identical to any in `taken` (dicts with family, body_color, signature) and as unlike them as the crowd allows. The same arguments always give
    the same character."""
    taken = taken or []
    candidates: list[Character | None] = []                  # each attempt is made once and looked at under every tier

    def attempt(n: int) -> Character | None:
        while len(candidates) <= n:
            candidates.append(character_from(seed_text, first_nonce + len(candidates)))
        return candidates[n]

    for delta in TIERS:
        for n in range(TRIES):
            c = attempt(n)
            if c and all(distinguishable(c, t["family"], t["body_color"], t["signature"], delta) for t in taken):
                return c
    raise RuntimeError(f"no valid face with a signature of its own was found in {TRIES} tries among {len(taken)} faces already in use")
