// A fake browser for the face manager: a clock, timers, frames, visibility and elements you drive by hand, and providers that count what they make and destroy.
import { createFaceManager } from "../../web/engine/manager.js";
import { createGovernor } from "../../web/engine/governor.js";

export function fakeEnv() {
  let t = 1000, next = 1;
  const timers = new Map(), frames = new Map(), vis = new Map();
  let tabCb = null, hiddenNow = false;
  const env = {
    now: () => t, document: {}, hidden: () => hiddenNow, reducedMotion: () => false, connected: el => el.connected !== false,
    requestFrame: cb => { const id = next++; frames.set(id, cb); return id; }, cancelFrame: id => { frames.delete(id); },
    setTimer: (fn, ms) => { const id = next++; timers.set(id, { at: t + ms, fn }); return id; }, clearTimer: id => { timers.delete(id); },
    onTabVisibility: cb => { tabCb = cb; },
    observeVisibility: (el, cb) => { vis.set(el, cb); return () => vis.delete(el); },
    layer: host => { const l = { host, removed: false }; host.layers.push(l); return l; },
    removeLayer: l => { l.removed = true; l.host.layers = l.host.layers.filter(x => x !== l); },
    badge: (host, kind) => { host.badge = kind; },
    report: () => {},
  };
  const driver = {
    get now() { return t; },
    pendingFrames: () => frames.size,
    pendingTimers: () => timers.size,
    /* run every frame callback that is waiting, `dt` ms later */
    frame(dt = 16) { t += dt; const run = [...frames.entries()]; frames.clear(); for (const [, cb] of run) cb(t); },
    /* move the clock `ms` forward, firing timers in order, with frames of `dt` ms between */
    advance(ms, dt = 16) {
      const end = t + ms;
      while (t < end) {
        const due = [...timers.entries()].filter(([, v]) => v.at <= t);
        for (const [id, v] of due) { timers.delete(id); v.fn(); }
        const step = Math.min(dt, end - t);
        if (frames.size) this.frame(step); else t += step;
      }
    },
    setVisible(el, visible) { vis.get(el)?.(visible); },
    tabHidden(hidden) { hiddenNow = hidden; tabCb?.(hidden); },
  };
  return { env, driver };
}

export function host(name = "x") { return { name, dataset: {}, layers: [], connected: true, badge: null }; }

export function fakeProviders({ failAnimated = false, manualPaint = false } = {}) {
  const count = { created: { "open-bot-avatar": 0, "static-portrait": 0 }, destroyed: { "open-bot-avatar": 0, "static-portrait": 0 }, looks: [] };
  const live = new Set(), gates = [];
  const make = id => ({
    id, requires: {}, available: () => ({ ok: true }),
    async create(layer, request) {
      if (id === "open-bot-avatar" && failAnimated) { const e = new Error("the renderer could not be loaded (HTTP 404)"); e.name = "ProviderUnavailable"; e.reason = "HTTP 404"; throw e; }
      count.created[id]++;
      const inst = { id, layer, request, kind: id === "open-bot-avatar" ? "animated" : "static", look(state, mood) { count.looks.push([id, typeof state === "string" ? state : state.id, mood]); }, quality() {}, painted: () => (manualPaint && id === "open-bot-avatar" ? new Promise(res => gates.push(res)) : Promise.resolve()), destroy() { count.destroyed[id]++; live.delete(inst); } };
      live.add(inst);
      return inst;
    },
  });
  const map = { "open-bot-avatar": make("open-bot-avatar"), "static-portrait": make("static-portrait") };
  return { registry: { get: id => { if (!map[id]) throw new Error(`no provider ${id}`); return map[id]; } }, count, paintAll() { gates.splice(0).forEach(g => g()); }, live: () => live.size, liveAnimated: () => [...live].filter(i => i.kind === "animated").length };
}

export const identity = (pid, material = "flat") => ({ person_id: pid, integrity: `fp-${pid}`, material, definition: { version: 1, id: `f-${pid}`, name: pid, body: { path: "M10 10L90 10L90 90L10 90Z" }, eyes: { x: 50, y: 50, spacing: 16, scale: 1 } }, body_color: "#ff6a1a", eye_color: "#151515", depth: 6 });

export function setup({ tier = "standard", failAnimated = false, manualPaint = false } = {}) {
  const { env, driver } = fakeEnv();
  const providers = fakeProviders({ failAnimated, manualPaint });
  const governor = createGovernor({ tier, now: env.now });
  const manager = createFaceManager({ providers: providers.registry, env, tier, governor });
  return { manager, env, driver, providers, governor };
}
