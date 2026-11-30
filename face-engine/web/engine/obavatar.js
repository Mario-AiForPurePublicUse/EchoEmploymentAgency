/*
 * The Open Bot Avatar provider: an animated face drawn in the browser by the vendored upstream renderer (face-engine/web/vendor/open-bot-avatar, MIT, byte-identical to the build the
 * hashes in SHA256SUMS name). Nothing here reaches the network, a camera or a microphone, and the renderer creates a WebGL context only if a face asks for the glass or fluffy material.
 *
 * The renderer is loaded the first time a face is animated, not when Echo opens. Materials are loaded only for the face that asks for one, and only where WebGL2 exists.
 */
import { requireIdentity } from "./identity.js";
import { ProviderUnavailable } from "./provider.js";

const BASE = new URL("../vendor/open-bot-avatar/", import.meta.url);
const PAINT_WAIT_MS = 10000;

function hasColour(canvas, probe) {
  const g = probe.getContext("2d", { willReadFrequently: true });
  g.clearRect(0, 0, 8, 8);
  g.drawImage(canvas, 0, 0, 8, 8);
  const px = g.getImageData(0, 0, 8, 8).data;
  for (let i = 3; i < px.length; i += 4) if (px[i] > 0) return true;
  return false;
}
let core = null;
const materials = {};

const loadCore = () => (core ??= import(new URL("dom/index.js", BASE).href));
async function loadMaterial(name) {
  if (name === "flat") return undefined;
  const mod = await (materials[name] ??= import(new URL(`dom/materials/${name}.js`, BASE).href));
  return mod[name];
}

export function createObAvatar({ webgl2 }) {
  return {
    id: "open-bot-avatar",
    label: "Open Bot Avatar",
    requires: { gpu: false },
    available: () => ({ ok: true, reason: "" }),
    async create(layer, request) {
      const { identity, state, mood, reducedMotion, allowMaterial } = request;
      requireIdentity(identity);
      const wantsMaterial = identity.material !== "flat" && allowMaterial !== false;
      if (wantsMaterial && !webgl2()) request.notice?.({ stage: "provider.create(open-bot-avatar)", person: identity.person_id, code: "webgl2_unavailable", reason: "no WebGL2 context could be created",
                                                          message: `the ${identity.material} material needs WebGL2, which this browser does not have, so the flat material is used` });
      const [dom, material] = await Promise.all([loadCore().catch(err => { throw new ProviderUnavailable("open-bot-avatar", `the renderer could not be loaded (${err.message})`); }),
                                                  wantsMaterial && webgl2() ? loadMaterial(identity.material) : undefined]);
      const mounted = dom.mountAvatar(layer, { definition: identity.definition, color: identity.body_color, eyeColor: identity.eye_color, depth: identity.depth, material,
                                                state, mood, reducedMotion, followPointer: false, label: identity.definition.name });
      let gone = false;
      return {
        kind: "animated",
        look(nextState, nextMood) { if (!gone) mounted.update({ state: nextState, mood: nextMood }); },
        quality(q) { if (!gone) mounted.update({ reducedMotion: q.reducedMotion }); },
        /* Settles when a picture is on screen: a canvas in the layer with a non-transparent pixel in it. A canvas alone is not enough, because the glass and fluffy finishes make theirs
           first and fill it when their shaders and meshes are ready, which can take seconds. The check is an 8 x 8 copy of the canvas, once per frame, until it finds colour. Gives up
           waiting after PAINT_WAIT_MS (a page nobody is looking at) so the face it replaces is never kept for ever. */
        painted: () => new Promise(resolve => {
          const t0 = performance.now(), probe = layer.ownerDocument.createElement("canvas");
          probe.width = probe.height = 8;
          const check = () => {
            const canvas = layer.querySelector("canvas");
            if (gone || performance.now() - t0 > PAINT_WAIT_MS || (canvas && canvas.width && hasColour(canvas, probe))) resolve();
            else requestAnimationFrame(check);
          };
          check();
        }),
        destroy() { if (!gone) { gone = true; mounted.destroy(); } },
      };
    },
  };
}
