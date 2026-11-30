/*
 * The face manager: one place that decides which faces are drawn, how, and for how long.
 *
 * A page that shows faces (a call, the companion, a profile) hands the manager an element for each one. The manager gives each face one of three modes:
 *   animated   the renderer is running for it
 *   static     the still portrait is shown and nothing is running: no loop, no canvas, no context
 *   none       nothing is drawn (the employee's provider is Disabled)
 * and moves faces between them as things change: who is speaking, what is on screen, whether the tab is visible, what the employee's settings say, whether the viewer turned video off,
 * and how well the computer is keeping up. Leaving "animated" destroys the renderer at once, so a face that is off costs nothing, and coming back draws the same face.
 *
 * Everything the manager needs from the browser comes in as `env` (timers, frames, visibility, elements), so a test drives it with a fake clock and counts exactly what was made and
 * destroyed. The browser's own env is in index.js.
 */
import { createGovernor } from "./governor.js";
import { createPoses, rendererState, resolve } from "./states.js";

export const GRACE_HIDDEN_MS = 1500;   // an element that scrolls out of view keeps its renderer this long, so scrolling back and forth does not rebuild it
export const TAB_HIDDEN_MS = 15000;    // a hidden tab keeps its renderers this long
export const SWEEP_MS = 5000;          // how often elements that left the page are noticed
export const SPOKE_RECENTLY_MS = 4000;
export const INTERRUPT_MS = 900;
export const PREVIEW_MS = 120000;       // an explicit preview (a settings screen) animates this long after the last interaction, then shows the still portrait
export const MAX_MATERIAL = 2;         // glass and fluffy each hold a WebGL context, and browsers allow only a handful
const ROLE_WEIGHT = { companion: 800, preview: 700, profile: 300, tile: 0 };
const DEFAULT_PREFS = { provider: "open-bot-avatar", video: "auto", quality: "automatic", reduced_motion: "system" };

export function createFaceManager({ providers, env, tier = "automatic", governor = createGovernor({ tier, now: env.now }) }) {
  const handles = new Set();
  const errors = [];
  const pending = new Set();
  let order = 0, viewerVideo = true, sampling = null, lastFrame = 0, sweepTimer = null, tabHiddenTimer = null, tabHidden = false, disposed = false;

  const note = err => { errors.push(err); env.report?.(err); };

  /* ---- deciding ------------------------------------------------------------------------------------------------ */
  const onScreen = h => h.visible || (h.hiddenSince != null && env.now() - h.hiddenSince < GRACE_HIDDEN_MS);
  const wantsNone = h => h.spec.prefs.provider === "disabled";
  const wantsStatic = h => h.spec.prefs.provider === "static-portrait" || h.spec.prefs.quality === "static" || h.spec.prefs.video === "off" || !viewerVideo || h.held || h.previewEnded || h.failed || tabHidden || !onScreen(h);
  const recent = h => env.now() - h.spokeAt < SPOKE_RECENTLY_MS;
  const resting = h => h.spec.prefs.quality === "power-efficient" && h.spec.role !== "companion" && !h.speaking && !recent(h);
  const score = h => (h.speaking ? 1000 : 0) + (recent(h) ? 500 : 0) + (ROLE_WEIGHT[h.spec.role] ?? 0) + (h.spec.size || 0) / 10 + (h.mode === "animated" ? 50 : 0) - h.order * 1e-6;

  function plan() {
    if (disposed) return;
    const animatable = [...handles].filter(h => !wantsNone(h) && !wantsStatic(h) && !resting(h)).sort((a, b) => score(b) - score(a));
    const animated = new Set(animatable.slice(0, governor.cap()));
    let materials = 0;
    for (const h of handles) {
      const mode = wantsNone(h) ? "none" : animated.has(h) ? "animated" : "static";
      const material = mode === "animated" && h.spec.identity.material !== "flat" && materials < MAX_MATERIAL && !["standard", "power-efficient"].includes(h.spec.prefs.quality);
      if (material) materials++;
      apply(h, mode, material);
    }
    sample();
  }

  const reduced = h => (h.spec.prefs.reduced_motion === "on" ? true : h.spec.prefs.reduced_motion === "off" ? false : env.reducedMotion());

  function apply(h, mode, material) {
    const key = `${mode}|${material ? "material" : "flat"}|${h.spec.identity.integrity ?? ""}|${h.spec.identity.material}|${reduced(h)}`;
    if (h.appliedKey === key) return;
    h.appliedKey = key;
    const token = ++h.seq;
    if (mode !== "animated") release(h);                      // leaving animation (or drawing nothing) tears the renderer down now, before anything else is made
    if (mode === "none") { env.badge(h.host, null); return; }
    const layer = env.layer(h.host);
    const provider = providers.get(mode === "animated" ? "open-bot-avatar" : "static-portrait");
    const request = { identity: h.spec.identity, doc: env.document, state: h.state, mood: h.face.mood, reducedMotion: reduced(h), allowMaterial: material, notice: note };
    if (mode === "animated" && !h.layer && !h.placeholder) showPlaceholder(h, request);
    const made = Promise.resolve().then(() => provider.create(layer, request)).then(instance => {
      if (h.disposed || h.seq !== token) { instance.destroy(); env.removeLayer(layer); return; }
      const before = { instance: h.instance, layer: h.layer, placeholder: h.placeholder };   // the old face goes only once the new one has painted, so switching never flashes empty
      h.layer = layer; h.instance = instance; h.mode = mode; h.placeholder = null;
      if (before.instance || before.layer || before.placeholder) {
        h.retiring.add(before);
        const done = () => { if (h.retiring.delete(before)) retire(before); };
        Promise.resolve(instance.painted?.()).then(done, done);                       // an instance with no painted() counts as painted at once
      }
      instance.look(h.state, h.face.mood);
      env.badge(h.host, h.face.badge, h.face.label);
      h.spec.onMode?.(mode);
      sample();
    }, err => {
      env.removeLayer(layer);
      if (h.disposed || h.seq !== token) return;
      const failure = { stage: `provider.create(${provider.id})`, person: h.spec.identity.person_id, code: err.name, message: err.message, reason: err.reason ?? "" };
      note(failure);
      h.host.dataset.faceError = `${failure.stage}: ${failure.message}`;
      if (mode === "animated") { h.failed = true; h.appliedKey = null; plan(); }          // an animated face that could not start shows the still one; the failure stays on record
    });
    pending.add(made);
    made.finally(() => pending.delete(made));
  }

  /* Everything this face is drawing goes now, including a layer that was waiting out its paint delay. */
  function release(h) {
    for (const old of h.retiring) retire(old);
    h.retiring.clear();
    retire({ instance: h.instance, layer: h.layer, placeholder: h.placeholder });
    h.instance = null; h.layer = null; h.placeholder = null; h.mode = "none";
  }
  function retire({ instance, layer, placeholder }) {
    instance?.destroy();
    if (layer) env.removeLayer(layer);
    if (placeholder) { placeholder.instance?.destroy(); env.removeLayer(placeholder.layer); }
  }
  /* While the renderer for a new animated face is being loaded (the first time, that is several files), the still portrait stands in, so the place is never empty. */
  function showPlaceholder(h, request) {
    const layer = env.layer(h.host), mine = { layer, instance: null };
    h.placeholder = mine;
    Promise.resolve().then(() => providers.get("static-portrait").create(layer, request)).then(instance => {
      if (h.placeholder === mine) mine.instance = instance; else { instance.destroy(); env.removeLayer(layer); }
    }, err => { note({ stage: "provider.create(static-portrait)", person: h.spec.identity.person_id, code: err.name, message: err.message, reason: err.reason ?? "" }); if (h.placeholder === mine) { env.removeLayer(layer); h.placeholder = null; } });
  }


  /* ---- the frame sampler: measures how the page is keeping up, only while something is animated ------------------ */
  /* Frames are measured only while something is being drawn continuously: a face under reduced motion lets the renderer's loop sleep, and measuring it would keep it awake. */
  const animating = () => [...handles].some(h => h.mode === "animated" && !reduced(h));
  function sample() {
    if (!animating() || tabHidden) { if (sampling != null) { env.cancelFrame(sampling); sampling = null; } lastFrame = 0; return; }
    if (sampling != null) return;
    const tick = t => {
      sampling = null;
      if (disposed) return;
      const dt = t - lastFrame;
      lastFrame = t;
      const changed = dt > 0 && dt < 250 && !env.hidden() && governor.observe(dt);
      if (animating() && !tabHidden) sampling = env.requestFrame(tick); else lastFrame = 0;
      if (changed) plan();
    };
    sampling = env.requestFrame(tick);
  }

  /* ---- elements that left the page, and tabs nobody is looking at ---------------------------------------------- */
  function sweep() {
    sweepTimer = null;
    for (const h of [...handles]) if (!env.connected(h.host)) h.dispose();
    if (handles.size) sweepTimer = env.setTimer(sweep, SWEEP_MS);
  }
  env.onTabVisibility?.(hidden => {
    if (hidden) tabHiddenTimer ??= env.setTimer(() => { tabHiddenTimer = null; tabHidden = true; plan(); }, TAB_HIDDEN_MS);
    else { if (tabHiddenTimer != null) { env.clearTimer(tabHiddenTimer); tabHiddenTimer = null; } tabHidden = false; plan(); }
  });

  /* ---- one face ------------------------------------------------------------------------------------------------- */
  function attach(host, spec) {
    if (disposed) throw new Error("The face manager was disposed.");
    if (!spec?.identity) throw new Error("A face needs an identity.");
    const h = {
      host, spec: { role: "tile", size: 0, ...spec, prefs: { ...DEFAULT_PREFS, ...(spec.prefs || {}) } }, order: order++, seq: 0, mode: "none", appliedKey: null, layer: null, instance: null, placeholder: null, retiring: new Set(),
      visible: true, hiddenSince: null, held: false, previewEnded: false, previewTimer: null, speaking: false, spokeAt: -Infinity, disposed: false, failed: false, channels: {}, level: () => 0, interruptTimer: null,
    };
    h.poses = createPoses(() => h.level());
    h.face = resolve({});
    h.state = rendererState("idle", h.poses);

    const set = channels => {
      if (h.disposed) return h.face;
      h.channels = { ...h.channels, ...channels };
      const before = h.face.face;
      h.face = resolve(h.channels);
      h.speaking = h.face.speaking;
      if (h.speaking) h.spokeAt = env.now();
      h.state = rendererState(h.face.face, h.poses);
      if (h.instance) { h.instance.look(h.state, h.face.mood); env.badge(h.host, h.face.badge, h.face.label); }
      if (h.face.face === "interrupted" && before !== "interrupted") {
        env.clearTimer(h.interruptTimer);
        h.interruptTimer = env.setTimer(() => { if (!h.disposed && h.channels.voice === "interrupted") set({ voice: "listening" }); }, INTERRUPT_MS);
      }
      if (before !== h.face.face) plan();
      return h.face;
    };
    const dispose = () => {
      if (h.disposed) return;
      h.disposed = true; h.seq++;
      h.stop?.();
      env.clearTimer(h.interruptTimer);
      env.clearTimer(h.previewTimer);
      release(h);
      env.badge(h.host, null);
      delete h.host.dataset.faceError;
      handles.delete(h);
      if (!handles.size && sweepTimer != null) { env.clearTimer(sweepTimer); sweepTimer = null; }
      sample();
    };
    h.dispose = dispose;
    /* An explicit preview is bounded: it stops animating PREVIEW_MS after the last time someone touched it, and touch() starts it again. */
    const startPreviewClock = () => {
      if (h.spec.role !== "preview") return;
      env.clearTimer(h.previewTimer);
      h.previewTimer = env.setTimer(() => { h.previewTimer = null; if (h.disposed) return; h.previewEnded = true; plan(); h.spec.onPreviewEnd?.(); }, PREVIEW_MS);
    };
    startPreviewClock();
    h.stop = env.observeVisibility(host, visible => {
      if (visible) { h.visible = true; h.hiddenSince = null; plan(); }
      else { h.visible = false; h.hiddenSince = env.now(); env.setTimer(plan, GRACE_HIDDEN_MS + 50); }
    });
    handles.add(h);
    sweepTimer ??= env.setTimer(sweep, SWEEP_MS);
    plan();
    return {
      set,                                                             /* the employee's situation, in channels (states.js): only what is given changes */
      levelFrom(fn) { h.level = fn; },                                 /* where the speech level comes from (speech.js) */
      raw(state, mood = "neutral") { h.state = state; h.face = { ...h.face, mood }; h.instance?.look(state, mood); },    /* the renderer's own state by name, for trying it; the next set() takes over again */
      update(next) { h.spec = { ...h.spec, ...next, prefs: { ...h.spec.prefs, ...(next.prefs || {}) } }; h.failed = false; h.appliedKey = null; plan(); },
      /* This viewer's own switch for this one face (a meeting's "animated faces" control): held, it shows the still portrait. It is not the employee's video setting and does not touch other faces. */
      hold(on) { h.held = !!on; plan(); },
      touch() { h.previewEnded = false; startPreviewClock(); plan(); },
      dispose,
      get mode() { return h.mode; },
      get face() { return h.face; },
      get host() { return h.host; },
      get error() { return h.host.dataset.faceError || ""; },
    };
  }

  return {
    attach,
    /* The viewer's own switch: off destroys every renderer on the page, on brings the same faces back. */
    setViewerVideo(on) { viewerVideo = !!on; plan(); },
    setTier(next) { governor.setTier(next); plan(); },
    plan,
    /* Resolves when every face that was being made has been made, or has failed on record. */
    async settled() { while (pending.size) await Promise.allSettled([...pending]); },
    stats() {
      const by = { animated: 0, static: 0, none: 0 };
      for (const h of handles) by[h.mode]++;
      return { handles: handles.size, ...by, cap: governor.cap(), ceiling: governor.ceiling(), frameMs: governor.ema(), sampling: sampling != null, errors: errors.slice(), changes: governor.history() };
    },
    errors: () => errors.slice(),
    dispose() {
      for (const h of [...handles]) h.dispose();
      disposed = true;
      for (const t of [sweepTimer, tabHiddenTimer]) if (t != null) env.clearTimer(t);
      if (sampling != null) env.cancelFrame(sampling);
    },
  };
}
