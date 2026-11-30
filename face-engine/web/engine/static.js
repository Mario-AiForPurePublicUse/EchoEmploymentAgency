/*
 * The static portrait provider: the same face as a still image, built here from the checked definition with DOM calls only (createElementNS and setAttribute: no markup string is
 * ever parsed). Nothing animates and no frame loop, canvas or WebGL context exists. It is also what every animated face falls back to when video is off.
 */
import { requireIdentity } from "./identity.js";

const SVG = "http://www.w3.org/2000/svg";
const EYE_W = 4, EYE_H = 11;
const r2 = v => String(Math.round(v * 100) / 100);

export function buildPortrait(identity, doc = document) {
  const { definition: d, body_color: body, eye_color: eyes } = requireIdentity(identity);
  const svg = doc.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", d.name);
  svg.setAttribute("class", "face-portrait");
  const path = doc.createElementNS(SVG, "path");
  path.setAttribute("d", d.body.path);
  path.setAttribute("fill", body);
  svg.append(path);
  const g = doc.createElementNS(SVG, "g");
  g.setAttribute("fill", eyes);
  const w = EYE_W * d.eyes.scale, h = EYE_H * d.eyes.scale;
  for (const cx of [d.eyes.x - d.eyes.spacing / 2, d.eyes.x + d.eyes.spacing / 2]) {
    const rect = doc.createElementNS(SVG, "rect");
    rect.setAttribute("x", r2(cx - w / 2)); rect.setAttribute("y", r2(d.eyes.y - h / 2)); rect.setAttribute("width", r2(w)); rect.setAttribute("height", r2(h)); rect.setAttribute("rx", r2(w / 2));
    g.append(rect);
  }
  svg.append(g);
  return svg;
}

export const staticPortrait = {
  id: "static-portrait",
  label: "Static portrait",
  requires: { gpu: false },
  available: () => ({ ok: true, reason: "" }),
  create(layer, { identity, doc }) {
    const svg = buildPortrait(identity, doc || layer.ownerDocument);
    layer.append(svg);
    return {
      kind: "static",
      look(state) { layer.dataset.look = state; },                       // CSS may dim an offline face; nothing is drawn differently
      quality() {},
      destroy() { svg.remove(); },
    };
  },
};
