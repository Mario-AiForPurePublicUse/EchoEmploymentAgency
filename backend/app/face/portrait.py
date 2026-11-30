"""The canonical neutral portrait: Echo's own still image of a character, drawn here from the stored definition, never uploaded and never taken from the browser.

It is a 100 x 100 SVG built only from numbers (the checked path, the eye layout) and two colours that must be #rrggbb. Nothing in it can carry markup, a script, a link or a font, so it is safe to
serve as an image and to inline. The live renderer draws the same silhouette and eyes, so a portrait and an animated face are recognizably the same character.
"""
import hashlib
import html
import re

from app.face import geometry as geo

HEX = re.compile(r"^#[0-9a-f]{6}$")


def n(x: float) -> str:
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def portrait_svg(defn: dict, body_color: str, eye_color: str) -> str:
    """The neutral portrait. Raises ValueError for a definition or a colour that is not acceptable, so a bad record can never become an image."""
    problems = geo.check(defn, strict=False)
    if problems:
        raise ValueError("definition refused: " + "; ".join(problems))
    for c in (body_color, eye_color):
        if not isinstance(c, str) or not HEX.match(c):
            raise ValueError(f"colour refused: {c!r} is not #rrggbb in lower case")
    eyes = defn["eyes"]
    w, h = geo.EYE_W * eyes["scale"], geo.EYE_H * eyes["scale"]
    cells = "".join(f'<rect x="{n(cx - w / 2)}" y="{n(cy - h / 2)}" width="{n(w)}" height="{n(h)}" rx="{n(w / 2)}"/>' for cx, cy in geo.eye_centers(eyes))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" role="img" aria-label="{html.escape(defn["name"], quote=True)}">'
            f'<path d="{defn["body"]["path"]}" fill="{body_color}"/><g fill="{eye_color}">{cells}</g></svg>')


def digest(*parts: str) -> str:
    """A short fixed fingerprint of text parts, for the integrity hash."""
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()
