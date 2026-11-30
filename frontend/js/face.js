import { S } from "./state.js";
import { esc } from "./util.js";

/*
 * Echo's side of the Face Engine. The engine (face-engine/web/engine) draws and manages faces; this file says which ones, where, and what they are doing.
 *
 * It is loaded only when a page has a face to animate, so the rest of Echo never waits for it. Anywhere else an employee's face is a still portrait
 * (state.js avatar()), which is an ordinary image and needs none of this.
 *
 * A call tile, a profile or a settings preview holds an empty element, `<div class="face-slot" data-face-slot="person-id">`, and calls mountSlots(root, channelsFor) after drawing.
 * A page that redraws its tiles wraps the redraw in keepSlots(), so the faces that are still there are not destroyed and made again each time something changes.
 */
let loading = null, loaded = null, failed = "";
const slots = new WeakMap();
const byPerson = new Map();                      // person id -> the faces on this page that show them
export { activityChannels, interrupted } from "/face/engine/echo-adapter.js";

export function load() {
  loading ??= import("/face/engine/index.js").then(m => { loaded = { m, faces: m.createFaces(), speech: m.createSpeechTracker() }; return loaded; }, err => {
    failed = `The Face Engine could not be loaded (${err.message}), so faces stay still pictures.`;
    console.error("[face] import /face/engine/index.js failed:", err);
    throw new Error(failed);
  });
  return loading;
}
export const loadError = () => failed;

/* The empty place for an animated face, or "" when this person has no approved face (the caller then draws the usual picture). */
export const faceSlot = (id, size = 150, role = "tile") => (S.faces.has(id) ? `<div class="face-slot" data-face-slot="${esc(id)}" data-face-role="${esc(role)}" style="--face-size:${Number(size) || 150}px"></div>` : "");

/* Give every new slot under `root` its face, and let go of the faces whose slots are gone. `channelsFor(id)` says what each is doing now. */
export async function mountSlots(root, channelsFor, identityFor = id => S.faces.get(id)) {
  const { faces } = await load();
  for (const slot of root.querySelectorAll("[data-face-slot]")) {
    const id = slot.dataset.faceSlot, identity = identityFor(id);
    if (!identity) continue;
    let face = slots.get(slot);
    if (!face) {
      face = faces.attach(slot, { identity, prefs: identity.preferences, role: slot.dataset.faceRole || "tile", size: slot.getBoundingClientRect().width });
      slots.set(slot, face);
      (byPerson.get(id) ?? byPerson.set(id, new Set()).get(id)).add(face);
    }
    face.set(channelsFor(id));
  }
}

/* The viewer's own switch for the faces under `root` (a call's "animated faces" control): held faces show the still portrait. It affects only these faces, on this page. */
export function holdSlots(root, held) {
  for (const slot of root.querySelectorAll("[data-face-slot]")) slots.get(slot)?.hold(held);
}

/* The face mounted in a slot, to change its situation or its settings (a preview does both). */
export const faceOf = slot => slots.get(slot) ?? null;

const facesOf = id => { const set = byPerson.get(id); if (set) for (const f of set) if (!f.host.isConnected) set.delete(f); return set ? [...set] : []; };

/* Let go of every face whose element has left the page (a drawer that closed), now, instead of waiting for the engine's own check. */
export function releaseDetached() {
  for (const set of byPerson.values()) for (const face of [...set]) if (!face.host.isConnected) { face.dispose(); set.delete(face); }
}

/* Let go of every face under `root` now (a call screen closing), instead of waiting for the engine to notice they are gone. */
export function releaseSlots(root) {
  for (const slot of root.querySelectorAll("[data-face-slot]")) { const f = slots.get(slot); if (f) { f.dispose(); slots.delete(slot); } }
}

/* Redraw a container without destroying the faces in it: the slots that are still wanted are lifted out and put back in the new markup. */
export function keepSlots(root, draw) {
  const kept = new Map([...root.querySelectorAll("[data-face-slot]")].map(s => [s.dataset.faceSlot, s]));
  draw();
  for (const fresh of root.querySelectorAll("[data-face-slot]")) {
    const old = kept.get(fresh.dataset.faceSlot);
    if (old && !fresh.firstChild) fresh.replaceWith(old);
  }
}

/* What the page tells the engine as things happen. All of them do nothing until the engine is loaded, because until then there is no face to tell. */
export function setChannels(root, id, channels) {
  if (!loaded) return;
  for (const slot of root.querySelectorAll(`[data-face-slot="${CSS.escape(id)}"]`)) slots.get(slot)?.set(channels);
}
export function setViewerVideo(on) { loaded?.faces.setViewerVideo(on); }
export const stats = () => loaded?.faces.stats() ?? null;

/* Speech Echo is playing for an employee. An utterance has a token, and only the current one can move a face: a late word or end from one that was interrupted is ignored. */
export const speech = {
  begin(session, token, person) {
    if (!loaded) return;
    loaded.speech.begin(session, token);
    for (const f of facesOf(person)) { f.levelFrom(() => loaded.speech.level()); f.set({ voice: "speaking" }); }
  },
  boundary(session, token) { loaded?.speech.boundary(session, token); },
  end(session, token, person) {
    if (!loaded || !loaded.speech.end(session, token)) return;
    for (const f of facesOf(person)) { f.levelFrom(() => 0); f.set({ voice: "listening" }); }
  },
  interrupt(session, person) {
    if (!loaded) return;
    loaded.speech.interrupt(session);
    for (const f of facesOf(person)) { f.levelFrom(() => 0); f.set({ voice: "interrupted" }); }
  },
};
