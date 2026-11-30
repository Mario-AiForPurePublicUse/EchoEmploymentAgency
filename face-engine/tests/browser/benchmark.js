/*
 * Face Engine browser benchmark. Run it on a page served by Echo (the companion page is the simplest): open the browser's console, paste this whole file, and read the result.
 *
 *   1. sign in to Echo in the same browser (a scratch server, never the real database)
 *   2. open  /face/companion.html
 *   3. paste this file into the console; it returns one object, and also leaves it in  window.__faceBenchmark
 *
 * What it measures, per scenario (one large face, four animated, fifteen faces as in a meeting, repeated entry and exit, video off):
 *   firstPaintMs      from attaching a face to its first painted pixel
 *   frameMs           main-thread time spent in animation-frame callbacks per frame (mean and 95th percentile). This is the cost of drawing, and it does not depend on how fast the
 *                     browser delivers frames, so it is valid in a window that is throttled; frames per second is reported only as what the browser delivered
 *   coreAt60Pct       frameMs x 60 / 10: the share of one CPU core the drawing would use at 60 frames per second
 *   heapMB            used JavaScript heap (Chromium only)
 *   canvases, webglContexts, handles, sampling   what is alive; all must return to zero after cleanup
 * It creates no employee and changes no data: it attaches faces built from generated definitions in this page only.
 */
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const { createFaces } = await import("/face/engine/index.js");
  const heap = () => (performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576 * 10) / 10 : null);

  // ---- instrumentation --------------------------------------------------------------------------------------------------------------------
  const frames = { n: 0, costs: [] }, contexts = { opened: 0 };
  const raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = cb => raf(t => { const s = performance.now(); cb(t); frames.costs.push(performance.now() - s); frames.n++; });
  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (type, ...rest) { if (/webgl/.test(type)) contexts.opened++; return getContext.call(this, type, ...rest); };
  const pct = (a, p) => { if (!a.length) return 0; const s = [...a].sort((x, y) => x - y); return s[Math.min(s.length - 1, Math.floor(p * s.length))]; };
  const mean = a => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0);
  const round = (v, d = 2) => Math.round(v * 10 ** d) / 10 ** d;
  const alive = () => ({ canvases: document.querySelectorAll("canvas").length, handles: faces.stats().handles, sampling: faces.stats().sampling });

  // ---- identities: made in the browser from the same numbers the server stores; only the shape matters here ------------------------------------
  const PALETTE = ["#ff6a1a", "#1f7cf2", "#1fbf68", "#f8a01c", "#8b5cf6", "#ec4899", "#14b3a5", "#e5484d", "#3a9bdc", "#8ac926", "#9d4edd", "#ff7f50", "#2ec4b6", "#ffca3a", "#4f5bd5"];
  const SHAPES = ["M50 20C72 20 82 38 82 54C82 72 68 84 50 84C32 84 18 72 18 54C18 38 28 20 50 20Z", "M20 30Q20 20 30 20L70 20Q80 20 80 30L80 70Q80 80 70 80L30 80Q20 80 20 70Z",
                  "M50 14C62 30 82 46 82 62C82 76 68 86 50 86C32 86 18 76 18 62C18 46 38 30 50 14Z", "M16 40Q16 24 32 24L68 24Q84 24 84 40L84 62Q84 76 70 76L30 76Q16 76 16 62Z"];
  const identity = (i, material = "flat") => ({ person_id: `bench-${i}`, integrity: `bench-${i}-${material}`, material, depth: 6, body_color: PALETTE[i % PALETTE.length], eye_color: "#151515",
    definition: { version: 1, id: `bench-${i}`, name: `Bench ${i}`, body: { path: SHAPES[i % SHAPES.length] }, eyes: { x: 50, y: 52, spacing: 18, scale: 1.1 } } });
  const stage = document.createElement("div");
  stage.style.cssText = "position:fixed;inset:0;z-index:99999;background:var(--canvas,#fff);overflow:auto;display:flex;flex-wrap:wrap;gap:8px;padding:8px;align-content:flex-start";
  document.body.append(stage);
  const slot = size => { const s = document.createElement("div"); s.className = "face-slot"; s.style.setProperty("--face-size", `${size}px`); stage.append(s); return s; };

  let faces = createFaces();
  const wait = async cond => { for (let i = 0; i < 400 && !cond(); i++) await sleep(25); };
  const sample = async ms => { frames.costs.length = 0; frames.n = 0; const t0 = performance.now(); await sleep(ms); const wall = (performance.now() - t0) / 1000; return { frameMs: round(mean(frames.costs), 3), frameP95Ms: round(pct(frames.costs, 0.95), 3), framesDelivered: frames.n, fpsDelivered: round(frames.n / wall, 1), coreAt60Pct: round(mean(frames.costs) * 60 / 10, 2) }; };
  const paintedPixels = el => { const c = el.querySelector("canvas"); if (!c || !c.width) return false; const t = document.createElement("canvas"); t.width = t.height = 8; const g = t.getContext("2d"); g.drawImage(c, 0, 0, 8, 8); return g.getImageData(0, 0, 8, 8).data.some((v, i) => i % 4 === 3 && v > 0); };
  const firstPaint = async (el, from) => { for (let i = 0; i < 800; i++) { if (paintedPixels(el)) return round(performance.now() - from, 1); await sleep(5); } return null; };
  const result = { when: new Date().toISOString(), userAgent: navigator.userAgent, hardwareConcurrency: navigator.hardwareConcurrency, deviceMemoryGB: navigator.deviceMemory ?? null,
                   displayHz: null, note: "frameMs is main-thread time per animation frame; fpsDelivered is what the browser delivered, which a hidden or unfocused window lowers", scenarios: {} };
  { let n = 0; const t0 = performance.now(); await new Promise(res => { const f = () => { n++; if (performance.now() - t0 < 1000) raf(f); else res(); }; raf(f); }); result.displayHz = n; }

  // ---- 1. one large face -------------------------------------------------------------------------------------------------------------------
  { const h0 = heap(), el = slot(640), t0 = performance.now(), f = faces.attach(el, { identity: identity(0), role: "companion", size: 640 });
    await wait(() => f.mode === "animated"); const ready = performance.now() - t0, paint = await firstPaint(el, t0);
    f.set({ voice: "speaking" }); f.levelFrom(() => 0.5 + 0.4 * Math.sin(performance.now() / 110));
    result.scenarios.oneLarge = { size: 640, readyMs: round(ready, 1), firstPaintMs: paint, ...(await sample(3000)), heapDeltaMB: round(heap() - h0, 1), ...alive() };
    f.dispose(); el.remove(); await sleep(300); result.scenarios.oneLarge.afterCleanup = alive(); }

  // ---- 2. four animated faces --------------------------------------------------------------------------------------------------------------
  { const h0 = heap(), els = [0, 1, 2, 3].map(() => slot(180)), t0 = performance.now(), fs = els.map((el, i) => faces.attach(el, { identity: identity(i), size: 180 }));
    await wait(() => fs.every(f => f.mode === "animated")); const ready = performance.now() - t0;
    fs[0].set({ voice: "speaking" }); fs[0].levelFrom(() => 0.5 + 0.4 * Math.sin(performance.now() / 110));
    result.scenarios.fourAnimated = { size: 180, readyMs: round(ready, 1), animated: faces.stats().animated, ...(await sample(3000)), heapDeltaMB: round(heap() - h0, 1), ...alive() };
    const off = performance.now(); faces.setViewerVideo(false); await sleep(300); const cost = await sample(1500);
    result.scenarios.fourAnimated.videoOff = { ...cost, canvases: alive().canvases, sampling: alive().sampling, tookMs: round(performance.now() - off, 1) };
    faces.setViewerVideo(true); await wait(() => faces.stats().animated === 4);
    fs.forEach(f => f.dispose()); els.forEach(e => e.remove()); await sleep(300); result.scenarios.fourAnimated.afterCleanup = alive(); }

  // ---- 3. a meeting of fifteen ---------------------------------------------------------------------------------------------------------------
  { const h0 = heap(), els = Array.from({ length: 15 }, () => slot(150)), t0 = performance.now(), fs = els.map((el, i) => faces.attach(el, { identity: identity(i), size: 150 }));
    await wait(() => faces.stats().animated + faces.stats().static === 15 && faces.stats().animated > 0); await sleep(600); const ready = performance.now() - t0;
    fs[3].set({ voice: "speaking" }); fs[3].levelFrom(() => 0.5 + 0.4 * Math.sin(performance.now() / 110));
    const s = faces.stats();
    result.scenarios.fifteenMeeting = { size: 150, readyMs: round(ready, 1), animated: s.animated, still: s.static, cap: s.cap, ceiling: s.ceiling, speakerAnimated: fs[3].mode === "animated", ...(await sample(3000)), heapDeltaMB: round(heap() - h0, 1), ...alive() };
    fs.forEach(f => f.dispose()); els.forEach(e => e.remove()); await sleep(300); result.scenarios.fifteenMeeting.afterCleanup = alive(); }

  // ---- 4. repeated entry and exit ------------------------------------------------------------------------------------------------------------
  { await sleep(300); const h0 = heap(), t0 = performance.now(); let peak = 0;
    for (let i = 0; i < 100; i++) { const el = slot(120), f = faces.attach(el, { identity: identity(i % 15), size: 120 }); if (i % 4 === 0) await wait(() => f.mode === "animated"); peak = Math.max(peak, alive().canvases); f.dispose(); el.remove(); }
    await sleep(500);
    result.scenarios.repeatedEntryExit = { cycles: 100, totalMs: round(performance.now() - t0, 0), peakCanvases: peak, heapDeltaMB: round(heap() - h0, 1), afterCleanup: alive() }; }

  // ---- 5. the glass material: contexts ---------------------------------------------------------------------------------------------------------
  { contexts.opened = 0; const els = [0, 1, 2, 3].map(() => slot(160)), fs = els.map((el, i) => faces.attach(el, { identity: identity(i, "glass"), prefs: { quality: "enhanced" }, size: 160 }));
    await wait(() => fs.every(f => f.mode === "animated")); await sleep(600);
    result.scenarios.glassFour = { webglContextsOpened: contexts.opened, note: "one is the capability probe; the manager allows at most two materials at once, so the other two glass faces draw flat", ...(await sample(2000)), ...alive() };
    fs.forEach(f => f.dispose()); els.forEach(e => e.remove()); await sleep(300); result.scenarios.glassFour.afterCleanup = alive(); }

  faces.dispose(); stage.remove();
  window.requestAnimationFrame = raf; HTMLCanvasElement.prototype.getContext = getContext;
  window.__faceBenchmark = result;
  return result;
})();
