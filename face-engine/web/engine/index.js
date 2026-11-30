/*
 * The Face Engine's browser entry: the browser's own env for the manager, and the pieces a page uses.
 *
 *   import { createFaces } from "/face/engine/index.js";
 *   const faces = createFaces();                       // one per page
 *   const face = faces.attach(element, { identity, prefs, role: "tile", size: 160 });
 *   face.set({ voice: "speaking" });                   // channels: see states.js
 *   faces.setViewerVideo(false);                       // every renderer on the page is destroyed; the still portraits stay
 */
import { createRegistry, audio2face } from "./provider.js";
import { staticPortrait } from "./static.js";
import { createObAvatar } from "./obavatar.js";
import { createFaceManager } from "./manager.js";
import { createGovernor } from "./governor.js";

export { checkIdentity, requireIdentity, portraitUrl } from "./identity.js";
export { resolve, FACE_STATES, BADGES, CHANNELS } from "./states.js";
export { createSpeechTracker } from "./speech.js";
export { buildPortrait } from "./static.js";

/* WebGL2 is asked about once, with one throw-away context that is released at once, because the glass and fluffy materials need it and a missing one must not be discovered by a failure. */
let webgl2Known = null;
function hasWebGL2(doc) {
  if (webgl2Known != null) return webgl2Known;
  try {
    const canvas = doc.createElement("canvas"), gl = canvas.getContext("webgl2");
    webgl2Known = !!gl;
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
  } catch (_) { webgl2Known = false; }
  return webgl2Known;
}

const BADGE_GLYPH = {
  problem: "M12 6v7M12 17v.01", approval: "M12 7v5l3 2", muted: "M4 4l16 16M9 9v2a3 3 0 0 0 5 2M15 9V6a3 3 0 0 0-5-1", working: "M5 12h3l2-5 4 10 2-5h3",
  waiting: "M7 5h10M7 19h10M8 5c0 5 8 5 8 14M16 5c0 5-8 5-8 14", offline: "M3 9a14 14 0 0 1 18 0M6 13a9 9 0 0 1 12 0M12 17v.01M4 4l16 16", thinking: "M7 12v.01M12 12v.01M17 12v.01",
};

export function browserEnv(win = window) {
  const doc = win.document, SVG = "http://www.w3.org/2000/svg";
  const observers = new Map();
  const io = typeof win.IntersectionObserver === "function"
    ? new win.IntersectionObserver(entries => { for (const e of entries) observers.get(e.target)?.(e.isIntersecting); }, { threshold: 0.01 })
    : null;
  return {
    document: doc,
    now: () => win.performance.now(),
    requestFrame: cb => win.requestAnimationFrame(cb),
    cancelFrame: id => win.cancelAnimationFrame(id),
    setTimer: (fn, ms) => win.setTimeout(fn, ms),
    clearTimer: id => win.clearTimeout(id),
    hidden: () => doc.hidden === true,
    connected: el => el.isConnected,
    reducedMotion: () => win.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true,
    onTabVisibility: cb => doc.addEventListener("visibilitychange", () => cb(doc.hidden === true)),
    observeVisibility(el, cb) {
      if (!io) return () => {};
      observers.set(el, cb); io.observe(el);
      return () => { observers.delete(el); io.unobserve(el); };
    },
    /* Each face lives in a layer of its own, so a new one can be made beside the old and the old removed when it is ready. */
    layer(host) { const d = doc.createElement("div"); d.className = "face-layer"; host.append(d); return d; },
    removeLayer(layer) { layer.remove(); },
    /* One small round mark in a corner. Built from DOM calls; the label is text, never markup. */
    badge(host, kind, label = "") {
      let b = host.querySelector(":scope > .face-badge");
      if (!kind) { b?.remove(); delete host.dataset.badge; return; }
      if (!b) {
        b = doc.createElement("span"); b.className = "face-badge";
        const svg = doc.createElementNS(SVG, "svg"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
        const path = doc.createElementNS(SVG, "path"); svg.append(path); b.append(svg); host.append(b);
      }
      b.dataset.kind = kind; b.title = label; b.setAttribute("role", "img"); b.setAttribute("aria-label", label);
      b.querySelector("path").setAttribute("d", BADGE_GLYPH[kind]);
      host.dataset.badge = kind;
    },
    report: err => console.error(`[face] ${err.stage}: ${err.message}`, err),
  };
}

export function createFaces({ win = window, tier = "automatic" } = {}) {
  const env = browserEnv(win);
  const hardware = { cores: win.navigator.hardwareConcurrency || 4, memory: win.navigator.deviceMemory || 4 };
  const providers = createRegistry([staticPortrait, createObAvatar({ webgl2: () => hasWebGL2(win.document) }), audio2face]);
  const governor = createGovernor({ tier, hardware, now: env.now });
  return { ...createFaceManager({ providers, env, tier, governor }), providers };
}
