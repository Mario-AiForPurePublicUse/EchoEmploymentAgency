/*
 * The companion page: one employee's face, large, on its own.
 *
 * It uses the Face Engine directly, and Echo's API only to ask who has a face and what it looks like (the same sign-in as the rest of Echo). It never reaches a camera or a
 * microphone: the page takes typed text and makes sound only from this page's own speakers.
 *
 * Replies are written by fixed rules (engine/companion-logic.js) unless a local model address is given, and then they are labelled as what they are: demonstration intelligence,
 * a model running on this computer that the person started, not the employee.
 */
import { createFaces, createSpeechTracker } from "./engine/index.js";
import { QUIET } from "./engine/states.js";
import { checkLocalEndpoint, demoReply, modelAnswer, modelRequest, syntheticSchedule } from "./engine/companion-logic.js";

const $ = s => document.querySelector(s);
const PREFIX = "eea.companion.";
const keep = {
  get(k, d = "") { try { return localStorage.getItem(PREFIX + k) ?? d; } catch (_) { return d; } },
  set(k, v) { try { localStorage.setItem(PREFIX + k, v); } catch (_) { /* a private window: the choice lasts until the page closes */ } },
};
const LABEL = { idle: "Idle", listening: "Listening", speaking: "Speaking", thinking: "Thinking", working: "Working", waiting: "Waiting", approval: "Waiting for approval", muted: "Muted",
                interrupted: "Interrupted", offline: "Offline", positive: "Pleased", problem: "Reporting a problem" };
const EXPRESSIONS = [["idle", {}], ["listening", { voice: "listening" }], ["speaking", null], ["thinking", { text: "composing" }], ["working", { exec: "working" }], ["waiting", { exec: "waiting" }],
                     ["approval", { exec: "approval" }], ["muted", { voice: "muted" }], ["interrupted", { voice: "interrupted" }], ["offline", { presence: "offline" }], ["positive", { positive: true }],
                     ["problem", { exec: "problem" }]];
const UPSTREAM = ["idle", "thinking", "working", "waiting", "blocked", "done"];
const sleep = ms => new Promise(r => setTimeout(r, ms));

class SignInNeeded extends Error {}
async function api(path) {
  const r = await fetch(path, { headers: { Accept: "application/json" } });
  if (r.status === 401) throw new SignInNeeded("Sign in to Echo first.");
  if (!r.ok) { let why = ""; try { why = (await r.json()).detail || ""; } catch (_) { /* no body */ } throw new Error(`${path} answered ${r.status}${why ? `: ${why}` : ""}`); }
  return r.json();
}

const note = (text, kind = "") => { const el = $("#coNote"); el.hidden = !text; el.textContent = text; el.dataset.kind = kind; };
const log = (who, text, err = false) => {
  const li = document.createElement("li");
  const b = document.createElement("b"), p = document.createElement("span");
  b.textContent = who; p.textContent = text; li.className = err ? "err" : ""; li.append(b, p);
  $("#coLog").append(li); li.scrollIntoView({ block: "nearest" });
};

async function main() {
  let people, identities;
  try { [identities, people] = await Promise.all([api("/api/face/identities"), api("/api/people")]); } catch (err) {
    $("#coActivity").textContent = err instanceof SignInNeeded ? "Sign in to Echo first, then open this page again." : "Could not load.";
    if (!(err instanceof SignInNeeded)) note(err.message, "error");
    return;
  }
  const faces = identities.items;
  if (!faces.length) { $("#coActivity").textContent = "No employee has a face to show yet."; return; }
  const byId = new Map(people.items.map(p => [p.id, p]));
  const wanted = new URLSearchParams(location.search).get("person") || keep.get("person");
  let current = faces.find(f => f.person_id === wanted) || faces[0];
  if (faces.length > 1) {
    $("#coPickWrap").hidden = false;
    $("#coPick").replaceChildren(...faces.map(f => Object.assign(document.createElement("option"), { value: f.person_id, textContent: `${byId.get(f.person_id)?.name ?? f.person_id}${f.status === "proposed" ? " (proposed face)" : ""}` })));
  }

  $("#coPick").value = current.person_id;
  const manager = createFaces();
  const speech = createSpeechTracker();
  let face = null, token = 0, stopSound = null, channels = { ...QUIET }, audioCtx = null, hold = null, useModel = false;

  const name = () => byId.get(current.person_id)?.name ?? current.person_id;
  const show = () => {
    const state = face.face.face;
    $("#coActivity").textContent = `${name()} · ${LABEL[state]}`;
    const mode = face.mode, prefs = current.preferences;
    $("#coMode").textContent = mode === "animated" ? `Drawn by Open Bot Avatar · ${current.material} material. Replies are fixed demonstration rules unless a local model is switched on below.`
      : mode === "static" ? `Still portrait: ${prefs.provider === "static-portrait" ? "this employee's provider is Static portrait" : prefs.video === "off" ? "video is off for this employee" : prefs.quality === "static" ? "its quality is Static" : "animation is off, or the face is not on screen"}.`
      : mode === "none" ? "No face is shown: this employee's provider is Disabled." : "Starting…";
    if (face.error) note(`The animated face could not start, so the still portrait is shown. ${face.error}`, "error");
  };
  const set = patch => { channels = { ...channels, ...patch }; face.set(channels); show(); };

  function mount() {
    face?.dispose();
    const slot = $("#coFace");
    slot.dataset.faceSlot = current.person_id;
    face = manager.attach(slot, { identity: current, prefs: current.preferences, role: "companion", size: slot.getBoundingClientRect().width, onMode: show });
    channels = { ...QUIET };
    face.set(channels);
    $("#coName").textContent = name();
    $("#coJob").textContent = byId.get(current.person_id)?.job_title ?? "";
    document.title = `${name()} · Echo Companion`;
    keep.set("person", current.person_id);
    history.replaceState(null, "", `?person=${encodeURIComponent(current.person_id)}`);
    show();
  }

  // ---- speech: a session, and a token for each utterance, so only the current one moves the face ----
  function interrupt() {
    if (!speech.speaking()) return;
    speech.interrupt("companion"); token++;
    stopSound?.(); stopSound = null;
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    face.levelFrom(() => 0);
    set({ voice: "interrupted" });
    setTimeout(() => { if (channels.voice === "interrupted") set({ voice: "listening" }); }, 950);       // the engine also returns it; this keeps the page's own copy in step
  }
  async function speak(text, after = null) {
    interrupt();
    const mine = ++token;
    speech.begin("companion", mine);
    face.levelFrom(() => speech.level());
    set({ voice: "speaking", text: "idle" });
    log(name(), text);
    const voice = $("#coVoice").value;
    try {
      if (voice === "browser") await speakBrowser(text, mine);
      else if (voice === "synthetic") await speakTones(text, mine);
      else await speakSilent(text, mine);
    } catch (err) {
      note(`Speech failed at ${voice}: ${err.message}`, "error");
      log("Speech", `${voice}: ${err.message}`, true);
    }
    if (token !== mine) return;                                                                       // interrupted or replaced: its end is not ours to act on
    speech.end("companion", mine);
    face.levelFrom(() => 0);
    set({ voice: "listening" });
    if (after) { set(after.channels); clearTimeout(hold); hold = setTimeout(() => set({ ...QUIET, voice: "listening" }), after.ms); }
  }
  function speakBrowser(text, mine) {
    if (!("speechSynthesis" in window) || typeof SpeechSynthesisUtterance === "undefined") throw new Error("this browser cannot speak aloud");
    return new Promise((resolve, reject) => {
      const u = new SpeechSynthesisUtterance(text);
      u.onboundary = e => { if (e.name === "word") speech.boundary("companion", mine); };
      u.onend = () => resolve();
      u.onerror = e => (e.error === "canceled" || e.error === "interrupted" ? resolve() : reject(new Error(`the browser's speech reported “${e.error}”`)));
      stopSound = () => resolve();
      speechSynthesis.speak(u);
    });
  }
  function audio() {
    audioCtx ??= new AudioContext();
    return audioCtx.state === "suspended" ? audioCtx.resume().then(() => audioCtx) : Promise.resolve(audioCtx);
  }
  async function speakTones(text, mine) {
    const ctx = await audio();
    if (token !== mine) return;
    const master = ctx.createGain(), analyser = ctx.createAnalyser();
    master.gain.value = 0.3; analyser.fftSize = 512;
    master.connect(analyser); analyser.connect(ctx.destination);
    speech.analyser("companion", mine, analyser);
    const { bursts, seconds } = syntheticSchedule(text), t0 = ctx.currentTime + 0.05, oscs = [];
    for (const b of bursts) {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "triangle"; o.frequency.setValueAtTime(b.hz, t0 + b.at); o.frequency.linearRampToValueAtTime(b.hz * 0.92, t0 + b.at + b.dur);
      g.gain.setValueAtTime(0, t0 + b.at); g.gain.linearRampToValueAtTime(b.gain, t0 + b.at + 0.02); g.gain.linearRampToValueAtTime(0, t0 + b.at + b.dur);
      o.connect(g); g.connect(master); o.start(t0 + b.at); o.stop(t0 + b.at + b.dur + 0.02); oscs.push(o);
    }
    await new Promise(resolve => {
      const timer = setTimeout(resolve, (seconds + 0.2) * 1000);
      stopSound = () => { clearTimeout(timer); for (const o of oscs) { try { o.stop(); } catch (_) { /* already stopped */ } } master.disconnect(); resolve(); };
    });
    master.disconnect();
  }
  async function speakSilent(text, mine) {
    const words = text.split(/\s+/).filter(Boolean).length;
    await new Promise(resolve => { const t = setTimeout(resolve, words * 320 + 300); stopSound = () => { clearTimeout(t); resolve(); }; });
    void mine;
  }

  // ---- what is said to it, and what it answers ----
  async function answer(text) {
    if (!useModel) { await sleep(550); return demoReply(text, name()); }
    const kind = $("#coKind").value, check = checkLocalEndpoint($("#coBase").value), model = $("#coModel").value.trim();
    if (!check.ok) throw new Error(`local model: ${check.reason}`);
    if (!model) throw new Error("local model: type the model's name first");
    const { url, init } = modelRequest(kind, check.base, model, text, name());
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 30000);
    let response;
    try { response = await fetch(url, { ...init, signal: ctl.signal }); } catch (err) {
      throw new Error(`local model: ${err.name === "AbortError" ? `no answer from ${url} within 30 seconds` : `could not reach ${url} (${err.name}: ${err.message}). Is it running, and does it allow this page to call it?`}`);
    } finally { clearTimeout(timer); }
    if (!response.ok) throw new Error(`local model: ${url} answered ${response.status} ${(await response.text()).slice(0, 200)}`);
    return { tag: "local-model", text: modelAnswer(kind, await response.json()) };
  }
  $("#coForm").onsubmit = async e => {
    e.preventDefault();
    const input = $("#coText"), text = input.value.trim();
    if (!text) return;
    input.value = "";
    interrupt();
    clearTimeout(hold);
    log("You", text);
    set({ ...QUIET, voice: "listening", text: "composing" });
    try {
      const reply = await answer(text);
      await speak(reply.text, reply.then || reply.channels ? { channels: { ...QUIET, ...(reply.then || {}), ...(reply.channels || {}) }, ms: reply.holdMs || 3000 } : null);
    } catch (err) {
      set({ ...QUIET, voice: "listening", exec: "problem" });
      note(err.message, "error"); log("Problem", err.message, true);
      hold = setTimeout(() => set({ ...QUIET, voice: "listening" }), 5000);
    }
  };
  $("#coStop").onclick = interrupt;
  addEventListener("keydown", e => { if (e.key === "Escape" && speech.speaking()) interrupt(); });

  // ---- the controls ----
  $("#coAnim").onclick = () => {
    const on = $("#coAnim").getAttribute("aria-pressed") !== "true";
    $("#coAnim").setAttribute("aria-pressed", String(on)); $("#coAnim").textContent = on ? "Animation On" : "Animation Off";
    keep.set("animation", on ? "1" : "0"); manager.setViewerVideo(on);
    setTimeout(show, 50);
  };
  if (keep.get("animation") === "0") { $("#coAnim").setAttribute("aria-pressed", "false"); $("#coAnim").textContent = "Animation Off"; manager.setViewerVideo(false); }
  $("#coFull").onclick = async () => {
    try { if (document.fullscreenElement) await document.exitFullscreen(); else await $("#co").requestFullscreen(); note(""); } catch (err) { note(`Full screen was refused: ${err.name}: ${err.message}`, "error"); }
  };
  document.addEventListener("fullscreenchange", () => { $("#coFull").textContent = document.fullscreenElement ? "Exit Full Screen" : "Full Screen"; });
  $("#coPick").onchange = e => { current = faces.find(f => f.person_id === e.target.value); interrupt(); mount(); };
  $("#coVoice").value = keep.get("voice", "synthetic");
  $("#coVoice").onchange = () => keep.set("voice", $("#coVoice").value);
  $("#coTone").onclick = () => speak("This is a test of the synthetic audio. The face follows how loud it is.");
  $("#coExpr").replaceChildren(...EXPRESSIONS.map(([k, patch]) => {
    const b = Object.assign(document.createElement("button"), { type: "button", className: "chip", textContent: LABEL[k] });
    b.onclick = () => { clearTimeout(hold); if (k === "speaking") speak("This is how I look while I speak."); else { interrupt(); set({ ...QUIET, ...patch }); } };
    return b;
  }));
  $("#coUp").replaceChildren(...UPSTREAM.map(k => {
    const b = Object.assign(document.createElement("button"), { type: "button", className: "chip", textContent: k });
    b.onclick = () => { interrupt(); face.raw(k, k === "done" ? "happy" : "neutral"); $("#coActivity").textContent = `${name()} · renderer state “${k}”`; };
    return b;
  }));

  // ---- the optional local model ----
  $("#coKind").value = keep.get("kind", "ollama"); $("#coBase").value = keep.get("base"); $("#coModel").value = keep.get("model");
  $("#coUse").onclick = () => {
    const modelNote = $("#coModelNote");
    if (useModel) { useModel = false; $("#coUse").setAttribute("aria-pressed", "false"); $("#coUse").textContent = "Use the Local Model"; modelNote.textContent = "Replies are written by fixed rules again."; return; }
    const check = checkLocalEndpoint($("#coBase").value);
    if (!check.ok) { modelNote.textContent = check.reason; return; }
    if (!$("#coModel").value.trim()) { modelNote.textContent = "Type the model's name first, for example gemma3."; return; }
    keep.set("kind", $("#coKind").value); keep.set("base", check.base); keep.set("model", $("#coModel").value.trim());
    useModel = true; $("#coUse").setAttribute("aria-pressed", "true"); $("#coUse").textContent = "Stop Using the Local Model";
    modelNote.textContent = `Replies now come from the model “${$("#coModel").value.trim()}” at ${check.base}. This is demonstration intelligence, not ${name()}.`;
  };

  mount();
  window.companion = { face: () => face, manager, speech, interrupt, speak, state: () => ({ channels, mode: face.mode, token, useModel }) };       // for the tests that drive this page
}

main().catch(err => { $("#coActivity").textContent = "Could not start."; note(`${err.name}: ${err.message}`, "error"); console.error(err); });
