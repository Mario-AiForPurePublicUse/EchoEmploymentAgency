"""An avatar definition, checked the way an untrusted file must be.

A definition (Open Bot Avatar's "definition contract v1") is geometry only: one filled outline in a 0..100 box and a pair of eyes. Echo accepts a STRICTER subset than the renderer does,
because the definitions it stores come from a generator and from nothing else:
- the path may use only M, L, Q, C and Z with absolute coordinates and exactly the arguments each takes (no relative commands, no arcs, no implied repeats), at most MAX_SEGMENTS commands
  and MAX_PATH_CHARS characters, one or two subpaths;
- every number is plain decimal; every coordinate lies inside the box; the outline stays within 8..92;
- the field set is exactly version, id, name, body.path, eyes.x/y/spacing/scale. Anything else (a colour, a URL, markup, a script, an unknown field) is refused;
- the eyes must sit inside the body with room to look around (the same measure the renderer uses, here computed independently; tests compare the two).
The functions are pure and raise nothing: `check` returns the list of reasons a definition was refused.
"""
import math
import re

VIEWBOX = 100.0
BODY_MIN, BODY_MAX = 8.0, 92.0          # the contract's soft target; stricter than the renderer's hard limits (6..94)
MAX_PATH_CHARS = 1200
MAX_SEGMENTS = 48
MAX_SUBPATHS = 2
EYE_W, EYE_H = 4.0, 11.0                # neutral eye size at scale 1, as in the renderer
EYE_MARGIN = 1.2
EYE_CLEARANCE_TARGET = 4.5              # the contract's strict target for generated avatars
GAZE_X, GAZE_Y, GAZE_CLEARANCE = 1.5, 1.1, 1.5
HAPPY_ARC = {"halfWidth": 0.72, "base": 0.1, "peak": 0.42, "stroke": 0.6}
TOP_KEYS = ("version", "id", "name", "body", "eyes")
EYE_KEYS = ("x", "y", "spacing", "scale")
ARGS = {"M": 2, "L": 2, "Q": 4, "C": 6, "Z": 0}
TOKEN = re.compile(r"[MLQCZ]|-?\d+(?:\.\d+)?")
ID = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")
NAME_BAD = re.compile(r"[\x00-\x1f<>]")

Point = tuple[float, float]


class PathError(ValueError):
    pass


def parse_path(path: str) -> list[tuple[str, list[float]]]:
    """The commands of a path, or PathError saying what is wrong with it."""
    if not isinstance(path, str) or not path.strip():
        raise PathError("the path is empty")
    if len(path) > MAX_PATH_CHARS:
        raise PathError(f"the path is {len(path)} characters long; the limit is {MAX_PATH_CHARS}")
    if re.sub(r"[MLQCZ]|-?\d+(?:\.\d+)?|[\s,]", "", path):
        raise PathError("the path has characters that are not part of M, L, Q, C, Z and plain decimal numbers")
    tokens = TOKEN.findall(path)
    cmds: list[tuple[str, list[float]]] = []
    i = 0
    while i < len(tokens):
        c = tokens[i]
        if c not in ARGS:
            raise PathError(f"a number appears where a command was expected ({c})")
        n = ARGS[c]
        args = tokens[i + 1:i + 1 + n]
        if len(args) < n or any(a in ARGS for a in args):
            raise PathError(f"{c} needs exactly {n} numbers")
        cmds.append((c, [float(a) for a in args]))
        i += 1 + n
    if len(cmds) > MAX_SEGMENTS:
        raise PathError(f"the path has {len(cmds)} commands; the limit is {MAX_SEGMENTS}")
    subs, open_ = 0, False
    for c, args in cmds:
        if c == "M":
            subs += 1
            open_ = True
        elif not open_:
            raise PathError("a drawing command comes before the first M or after a Z without a new M")
        elif c == "Z":
            open_ = False
        if any(not (0.0 <= a <= VIEWBOX) for a in args):
            raise PathError(f"a coordinate is outside the 0..{int(VIEWBOX)} box")
    if cmds[0][0] != "M" or cmds[-1][0] != "Z":
        raise PathError("the path must begin with M and end with Z")
    if subs > MAX_SUBPATHS:
        raise PathError(f"the path has {subs} subpaths; the limit is {MAX_SUBPATHS}")
    return cmds


def flatten(cmds: list[tuple[str, list[float]]], steps: int = 10) -> list[list[Point]]:
    """The outline as polygons (one per subpath), curves sampled."""
    polys: list[list[Point]] = []
    cur: list[Point] = []
    pos: Point = (0.0, 0.0)
    for c, a in cmds:
        if c == "M":
            if cur:
                polys.append(cur)
            cur, pos = [(a[0], a[1])], (a[0], a[1])
        elif c == "L":
            cur.append((a[0], a[1]))
            pos = (a[0], a[1])
        elif c == "Q":
            p0 = pos
            for k in range(1, steps + 1):
                t = k / steps
                m = 1 - t
                cur.append((m * m * p0[0] + 2 * m * t * a[0] + t * t * a[2], m * m * p0[1] + 2 * m * t * a[1] + t * t * a[3]))
            pos = (a[2], a[3])
        elif c == "C":
            p0 = pos
            for k in range(1, steps + 1):
                t = k / steps
                m = 1 - t
                cur.append((m ** 3 * p0[0] + 3 * m * m * t * a[0] + 3 * m * t * t * a[2] + t ** 3 * a[4], m ** 3 * p0[1] + 3 * m * m * t * a[1] + 3 * m * t * t * a[3] + t ** 3 * a[5]))
            pos = (a[4], a[5])
    if cur:
        polys.append(cur)
    return polys


def bounds(polys: list[list[Point]]) -> tuple[float, float, float, float]:
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def area(polys: list[list[Point]]) -> float:
    """Filled area, units squared: the signed areas of the subpaths added up (a hole winds the other way, so it subtracts)."""
    total = 0.0
    for poly in polys:
        n = len(poly)
        total += sum(poly[k][0] * poly[(k + 1) % n][1] - poly[(k + 1) % n][0] * poly[k][1] for k in range(n)) / 2
    return abs(total)


def winding(polys: list[list[Point]], x: float, y: float) -> int:
    w = 0
    for poly in polys:
        n = len(poly)
        for i in range(n):
            ax, ay = poly[i]
            bx, by = poly[(i + 1) % n]
            if ay <= y:
                if by > y and (bx - ax) * (y - ay) - (x - ax) * (by - ay) > 0:
                    w += 1
            elif by <= y and (bx - ax) * (y - ay) - (x - ax) * (by - ay) < 0:
                w -= 1
    return w


def eye_centers(eyes: dict) -> tuple[Point, Point]:
    return (eyes["x"] - eyes["spacing"] / 2, eyes["y"]), (eyes["x"] + eyes["spacing"] / 2, eyes["y"])


def _pill(cx: float, cy: float, scale: float, margin: float) -> list[Point]:
    hw = EYE_W * scale / 2 + margin
    hh = EYE_H * scale / 2 + margin
    straight = max(0.0, hh - hw)
    pts: list[Point] = []
    for k in range(16):
        a = k / 16 * math.tau
        s = math.sin(a)
        pts.append((cx + math.cos(a) * hw, cy + s * hw + (1 if s > 0 else -1 if s < 0 else 0) * straight))
    for f in (-0.5, 0.0, 0.5):
        pts += [(cx - hw, cy + f * straight), (cx + hw, cy + f * straight)]
    pts.append((cx, cy))
    return pts


def _drawn(cx: float, cy: float, scale: float, margin: float) -> list[Point]:
    """Everything the renderer may draw for one eye: the pill and the wider happy arc."""
    pts = _pill(cx, cy, scale, margin)
    w, h = EYE_W * scale, EYE_H * scale
    x0, x1 = cx - HAPPY_ARC["halfWidth"] * w, cx + HAPPY_ARC["halfWidth"] * w
    yb, yc = cy + HAPPY_ARC["base"] * h, cy - HAPPY_ARC["peak"] * h
    r = HAPPY_ARC["stroke"] * w / 2 + margin
    for i in range(9):
        t = i / 8
        m = 1 - t
        x = m * m * x0 + 2 * m * t * cx + t * t * x1
        y = (m * m + t * t) * yb + 2 * m * t * yc
        for k in range(8):
            a = k / 8 * math.tau
            pts.append((x + math.cos(a) * r, y + math.sin(a) * r))
    return pts


def eyes_fit(polys: list[list[Point]], eyes: dict, dx: float, dy: float, margin: float, drawn: bool = False) -> bool:
    for cx, cy in eye_centers(eyes):
        for x, y in (_drawn if drawn else _pill)(cx + dx, cy + dy, eyes["scale"], margin):
            if winding(polys, x, y) == 0:
                return False
    return True


def eye_clearance(polys: list[list[Point]], eyes: dict) -> float:
    """The largest gap, to 0.1 unit, between everything the eyes may draw and the outline; 0 if they touch it."""
    if not eyes_fit(polys, eyes, 0, 0, 0, True):
        return 0.0
    lo, hi = 0.0, 20.0
    while hi - lo > 0.05:
        mid = (lo + hi) / 2
        if eyes_fit(polys, eyes, 0, 0, mid, True):
            lo = mid
        else:
            hi = mid
    return math.floor(lo * 10) / 10


def gaze_range(polys: list[list[Point]], eyes: dict) -> dict[str, float]:
    """How far (0..1) the drawn eyes can travel each way and keep GAZE_CLEARANCE from the outline."""
    def reach(ux: float, uy: float) -> float:
        for k in (1.0, 0.8, 0.6, 0.4, 0.2):
            if eyes_fit(polys, eyes, ux * k * GAZE_X * eyes["scale"], uy * k * GAZE_Y * eyes["scale"], GAZE_CLEARANCE, True):
                return k
        return 0.0
    return {"left": reach(-1, 0), "right": reach(1, 0), "up": reach(0, -1), "down": reach(0, 1)}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check(defn, strict: bool = True) -> list[str]:
    """Why this definition is refused, as a list of plain sentences; empty means it is acceptable. `strict` adds the contract's targets for generated avatars (room for the face to look around)."""
    if not isinstance(defn, dict):
        return ["the definition must be a JSON object"]
    errors: list[str] = []
    for k in defn:
        if k not in TOP_KEYS:
            errors.append(f'unknown field "{k}"')
    if defn.get("version") != 1 or isinstance(defn.get("version"), bool):
        errors.append("version must be 1")
    i = defn.get("id")
    if not isinstance(i, str) or not ID.match(i):
        errors.append("id must be a lowercase slug of 1-40 characters")
    n = defn.get("name")
    if not isinstance(n, str) or not n.strip() or len(n.strip()) > 40 or NAME_BAD.search(n):
        errors.append("name must be 1-40 printable characters without < or >")
    body, eyes = defn.get("body"), defn.get("eyes")
    path = None
    if not isinstance(body, dict):
        errors.append("body must be an object with a path")
    else:
        errors += [f'unknown field "body.{k}"' for k in body if k != "path"]
        path = body.get("path")
        if not isinstance(path, str):
            errors.append("body.path must be a string")
            path = None
    ok_eyes = False
    if not isinstance(eyes, dict):
        errors.append("eyes must be an object with x, y, spacing and scale")
    else:
        errors += [f'unknown field "eyes.{k}"' for k in eyes if k not in EYE_KEYS]
        if any(not _num(eyes.get(k)) for k in EYE_KEYS):
            errors.append("eyes.x, eyes.y, eyes.spacing and eyes.scale must be finite numbers")
        else:
            ok_eyes = True
            if not 0.6 <= eyes["scale"] <= 1.8:
                errors.append("eyes.scale is outside 0.6..1.8")
            if not EYE_W * eyes["scale"] * 1.75 <= eyes["spacing"] <= 40:
                errors.append("eyes.spacing is outside the range allowed for its scale")
    polys = None
    if path is not None:
        try:
            cmds = parse_path(path)
            polys = flatten(cmds)
        except PathError as err:
            errors.append(f"body.path: {err}")
    if polys:
        x0, y0, x1, y1 = bounds(polys)
        if x0 < BODY_MIN or y0 < BODY_MIN or x1 > BODY_MAX or y1 > BODY_MAX:
            errors.append(f"body.path leaves the safe area {int(BODY_MIN)}..{int(BODY_MAX)}")
        if max(x1 - x0, y1 - y0) < 40 or min(x1 - x0, y1 - y0) < 14:
            errors.append("the body is too small to carry a face")
        if area(polys) < 600:
            errors.append("the body's filled area is under 600 units squared")
        if ok_eyes and not eyes_fit(polys, eyes, 0, 0, EYE_MARGIN):
            errors.append("the eyes do not sit inside the body with their margin")
        elif ok_eyes and strict:
            if eye_clearance(polys, eyes) < EYE_CLEARANCE_TARGET:
                errors.append(f"the eyes have less than {EYE_CLEARANCE_TARGET} units of room")
            gr = gaze_range(polys, eyes)
            if min(gr.values()) < 0.6:
                errors.append("the eyes cannot look around far enough without touching the outline")
    return errors
