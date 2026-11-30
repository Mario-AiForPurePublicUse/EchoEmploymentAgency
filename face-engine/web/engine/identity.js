/*
 * What the browser accepts as a face, before any renderer sees it.
 *
 * The server only ever stores definitions its own checker accepted, but a definition is also read from the network, a cache and a test. So the browser checks again, with rules at least as
 * strict as the renderer's: exactly the allowed fields, a body made only of the path commands the generator writes (no markup, no URL, no script, no font), colours that are #rrggbb,
 * and numbers in range. Anything else is refused with the reason, and nothing is drawn from it.
 */
const SLUG = /^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/;
const PERSON = /^[a-z0-9][a-z0-9_.:-]{0,63}$/;
const PATH = /^[MLQCZ0-9 .\-]+$/;
const HEX = /^#[0-9a-f]{6}$/;
const NAME = /^[^<>\u0000-\u001f]{1,40}$/;
export const MATERIALS = ["flat", "glass", "fluffy"];
const own = (o, keys) => o && typeof o === "object" && !Array.isArray(o) && Object.keys(o).length === keys.length && keys.every(k => Object.prototype.hasOwnProperty.call(o, k));
const num = (v, lo, hi) => typeof v === "number" && Number.isFinite(v) && v >= lo && v <= hi;

/* The reasons an identity is not acceptable, or an empty list. */
export function checkIdentity(identity) {
  const errors = [];
  if (!identity || typeof identity !== "object") return ["the identity is not an object"];
  if (typeof identity.person_id !== "string" || !PERSON.test(identity.person_id)) errors.push("person_id is not a plain employee id");
  const d = identity.definition;
  if (!own(d, ["version", "id", "name", "body", "eyes"])) errors.push("definition must have exactly version, id, name, body and eyes");
  else {
    if (d.version !== 1) errors.push("definition version must be 1");
    if (typeof d.id !== "string" || !SLUG.test(d.id)) errors.push("definition id is not a lowercase slug");
    if (typeof d.name !== "string" || !NAME.test(d.name)) errors.push("definition name must be 1-40 characters without < or >");
    if (!own(d.body, ["path"]) || typeof d.body.path !== "string" || d.body.path.length > 1200 || !PATH.test(d.body.path)) errors.push("body path may only use M L Q C Z, numbers, spaces, points and minus signs, up to 1200 characters");
    if (!own(d.eyes, ["x", "y", "spacing", "scale"])) errors.push("eyes must have exactly x, y, spacing and scale");
    else {
      for (const k of ["x", "y"]) if (!num(d.eyes[k], 0, 100)) errors.push(`eyes.${k} must be a number from 0 to 100`);
      if (!num(d.eyes.spacing, 4, 40)) errors.push("eyes.spacing must be a number from 4 to 40");
      if (!num(d.eyes.scale, 0.6, 1.8)) errors.push("eyes.scale must be a number from 0.6 to 1.8");
    }
  }
  for (const k of ["body_color", "eye_color"]) if (typeof identity[k] !== "string" || !HEX.test(identity[k])) errors.push(`${k} must be #rrggbb in lower case`);
  if (!MATERIALS.includes(identity.material)) errors.push(`material must be one of ${MATERIALS.join(", ")}`);
  if (!Number.isInteger(identity.depth) || identity.depth < 0 || identity.depth > 14) errors.push("depth must be a whole number from 0 to 14");
  return errors;
}

/* Throws with every reason if the identity is not acceptable. The renderer is never given a record that has not passed this. */
export function requireIdentity(identity) {
  const errors = checkIdentity(identity);
  if (errors.length) throw new Error(`The face for ${identity?.person_id ?? "this employee"} was refused: ${errors.join("; ")}.`);
  return identity;
}

/* The address of the server-drawn neutral portrait, which changes when the face does (the integrity fingerprint is in it). */
export const portraitUrl = identity => `/api/face/portrait/${encodeURIComponent(identity.person_id)}.svg?v=${encodeURIComponent(String(identity.integrity || "").slice(0, 12))}`;
