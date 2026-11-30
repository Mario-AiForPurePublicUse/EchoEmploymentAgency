import { api } from "./api.js";
import { S, agentList, avatar, can, fullName } from "./state.js";
import { $, $$, esc, newKey, store, toast } from "./util.js";
import { mountThread } from "./thread.js";
import { canListen, canSpeak, listen, speak, stopSpeaking } from "./voice.js";
import { openNotes } from "./meeting.js";
import { connectAudio } from "./rtc.js";
import { activityChannels, faceSlot, holdSlots, keepSlots, loadError, mountSlots, releaseSlots, speech as faceSpeech } from "./face.js";

/*
 * The call screen, and the voice meeting inside it. It is laid out like Teams: a tile for everyone, a control bar, and a side panel.
 *
 * What is real: the meeting (its record, consent, notes and history), who is in the call, your own microphone, camera and screen shown here,
 * speech recognition in your browser, a live transcript that is kept only while everyone agrees, the coordinator that decides who may speak,
 * an agent's voice played from a profile, and your microphone sent straight to the other people in the call (rtc.js, encrypted, not through Echo). Audio is never recorded.
 * PLACEHOLDER: no model is connected, so an agent cannot join, understand or answer. Camera and screen are not sent to other people yet.
 */
const ic = p => `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
const ICON = {
  mic: ic(`<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>`),
  micOff: ic(`<path d="M3 3l18 18M9 9v2a3 3 0 0 0 5 2.2M15 9.3V6a3 3 0 0 0-5.7-1.3M5 11a7 7 0 0 0 11 5.7M19 11a7 7 0 0 1-.6 2.8M12 18v3"/>`),
  cam: ic(`<rect x="3" y="6" width="12" height="12" rx="3"/><path d="M15 10.5l6-3v9l-6-3"/>`),
  camOff: ic(`<path d="M3 3l18 18M15 12.5V9a3 3 0 0 0-3-3H8M5.2 6.2A3 3 0 0 0 3 9v6a3 3 0 0 0 3 3h6a3 3 0 0 0 2.8-2M15 10.5l6-3v9l-3.4-1.7"/>`),
  share: ic(`<rect x="3" y="4" width="18" height="12" rx="2.5"/><path d="M12 20v-4M8 20h8M12 12V8M9.5 10.5L12 8l2.5 2.5"/>`),
  chat: ic(`<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z"/>`),
  words: ic(`<path d="M4 6h16M4 12h10M4 18h14"/>`),
  people: ic(`<circle cx="9" cy="8" r="3.2"/><path d="M3 19c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5M16 5.2a3 3 0 0 1 0 5.6M18 14c2 .6 3 2.2 3 4.5"/>`),
  speaker: ic(`<path d="M4 9v6h4l5 4V5L8 9H4zM17 8.5a5 5 0 0 1 0 7"/>`),
  speakerOff: ic(`<path d="M4 9v6h4l5 4V5L8 9H4zM17 9l4 6M21 9l-4 6"/>`),
  hand: ic(`<path d="M8 12V6a1.5 1.5 0 0 1 3 0v5M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v8c0 3.5-2 6-5.5 6S6 18 5 15l-1.3-3.2a1.5 1.5 0 0 1 2.6-1.4L8 12"/>`),
  leave: ic(`<path d="M4 14c4.5-4 11.5-4 16 0l-2 2.6-3-1.3v-2.4a10 10 0 0 0-6 0v2.4l-3 1.3z"/>`),
};

let active = null;       // one call screen at a time

const enc = encodeURIComponent;
const mmss = ms => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

/* The real reason a microphone, camera or screen could not start, in plain words. */
function mediaMessage(err, what) {
  if (err.message === "INSECURE") return `Your browser only allows the ${what} on an https page or on this computer's own address. Open Echo at http://127.0.0.1:8770 on the computer that runs it, or set up https for the tailnet address.`;
  if (err.name === "NotAllowedError") return `The ${what} was blocked. Allow it for this page in the browser's address bar, then try again.`;
  if (err.name === "NotFoundError") return `No ${what} was found on this device.`;
  if (err.name === "NotReadableError") return `The ${what} is in use by another program, so Echo cannot open it.`;
  return `Could not start the ${what}: ${err.name}${err.message ? ` (${err.message})` : ""}.`;
}
const needMedia = fn => { if (!navigator.mediaDevices?.[fn]) throw new Error("INSECURE"); return navigator.mediaDevices[fn].bind(navigator.mediaDevices); };
const stop = stream => stream?.getTracks().forEach(t => t.stop());

export async function openCall(cid, room, onClosed = () => {}) {
  if (active) { active.focus(); return; }
  let call;
  try { call = await api(`/channels/${enc(cid)}/calls`, { method: "POST", key: newKey() }); } catch (err) { toast(err.message); return; }

  const media = { mic: null, cam: null, screen: null };
  const view = { panel: store.get("panel", "chat"), open: false };
  const voice = { rec: null, speaking: false, speakerOn: store.get("speaker", "1") !== "0", loud: 0, sentStart: false, interim: "", eventCursor: 0, lines: [], transcriptCursor: 0, facesOn: store.get("faces", "1") !== "0", agent: "" };
  let meet = null, dead = false, poller = null, eventsTimer = null, clock = null, meter = 0, signature = "", thread = null;
  const mid = call.meeting_id;
  document.body.insertAdjacentHTML("beforeend", `<div class="call" id="call" role="dialog" aria-modal="true" aria-label="Call" tabindex="-1">
    <header class="ctop"><div class="ctitle"><b id="cName"></b><span class="ctime" id="cTime" aria-label="Time in the call">0:00</span><span class="pill ps-active">In call</span>
        <span class="pill" id="cMic"></span><button class="chip" id="cTr" type="button"></button><button class="chip" id="cFaces" type="button" hidden></button></div>
      <p class="cnote" id="cNote"></p></header>
    <div class="cmain"><div class="stage" id="stage"></div>
      <aside class="cside" id="cSide" aria-label="Call panel" hidden><div class="rtabs ctabs" role="tablist"><button class="rtab" role="tab" id="pChat" type="button">Chat</button><button class="rtab" role="tab" id="pWords" type="button">Transcript</button><button class="rtab" role="tab" id="pPeople" type="button">People</button><i class="rind" id="pInd" aria-hidden="true"></i></div>
        <div class="cpane" id="cChat"></div><div class="cpane" id="cWords" hidden></div><div class="cpane" id="cPeople" hidden></div></aside></div>
    <footer class="cbar" role="toolbar" aria-label="Call controls">
      <button class="cb" id="bMic" type="button" aria-pressed="false"><span class="ci"></span><span class="cl">Mic</span></button>
      <button class="cb" id="bCam" type="button" aria-pressed="false"><span class="ci"></span><span class="cl">Camera</span></button>
      <button class="cb" id="bShare" type="button" aria-pressed="false"><span class="ci">${ICON.share}</span><span class="cl">Share</span></button>
      <button class="cb" id="bSpk" type="button" aria-pressed="true"><span class="ci"></span><span class="cl">Speaker</span></button>
      <button class="cb" id="bChat" type="button" aria-pressed="false"><span class="ci">${ICON.chat}</span><span class="cl">Chat</span></button>
      <button class="cb" id="bWords" type="button" aria-pressed="false"><span class="ci">${ICON.words}</span><span class="cl">Transcript</span></button>
      <button class="cb" id="bPeople" type="button" aria-pressed="false"><span class="ci">${ICON.people}</span><span class="cl">People</span><span class="cn" id="cCount"></span></button>
      <button class="cb leave" id="bLeave" type="button"><span class="ci">${ICON.leave}</span><span class="cl">Leave</span></button></footer></div>`);
  const el = $("#call");
  $("#cName", el).textContent = room.kind === "group" ? room.name : room.members.filter(m => m !== S.me).map(fullName).join(", ") || "Call";
  requestAnimationFrame(() => el.classList.add("in"));
  el.focus();
  const link = { state: "connecting", detail: "" };
  const rtc = connectAudio({ callId: call.id, me: S.me,
    onLevel: (id, level) => $(`.tile2[data-person="${CSS.escape(id)}"]`, el)?.style.setProperty("--lvl", level.toFixed(2)),
    onState: s => { Object.assign(link, s); if (!dead) drawHeader(); } });


  const me = () => meet?.people.find(p => p.id === S.me);
  const host = () => call.started_by === S.me || can("meetings");
  const person = id => meet?.people.find(p => p.id === id) || call.participants.find(p => p.person === id);

  // --- drawing ------------------------------------------------------------------------------------------
  const activityText = p => {
    if (p.person === S.me) return media.mic ? "Mic on" : "Mic off";
    const m = meet?.people.find(x => x.id === p.person);
    if (!m) return p.state === "invited" ? (call.brain.connected ? "Ringing…" : "Invited") : { joined: "In the call", left: "Left", declined: "Declined", removed: "Removed" }[p.state];
    return m.activity === "disconnected" && !call.brain.connected && m.kind === "agent" ? "Disconnected · no model connected" : m.activity_label;
  };
  const tile = p => {
    const mine = p.person === S.me, video = mine && media.cam, m = meet?.people.find(x => x.id === p.person), job = S.byId.get(p.person)?.job_title || "";
    const speaking = meet?.speaker === p.person, agent = p.kind === "agent";
    return `<div class="tile2 ${mine ? "self" : ""} ${speaking ? "speaking" : ""} st-${esc(p.state)} act-${esc(m?.activity || "")}" data-person="${esc(p.person)}">
      ${video ? `<video class="tvid" id="selfVideo" autoplay muted playsinline></video>` : faceSlot(p.person, 180) || avatar(p.person, "xl", false)}
      ${agent && p.state !== "left" ? `<button class="hand" type="button" data-attn="${esc(p.person)}" title="Ask ${esc(fullName(p.person))} for attention" aria-label="Ask ${esc(fullName(p.person))} for attention">${ICON.hand}</button>` : ""}
      <div class="tname"><i class="tmic ${mine ? (media.mic ? "on" : "") : m?.muted ? "" : p.state === "joined" ? "on" : ""}" aria-hidden="true"></i><b>${mine ? "You" : esc(fullName(p.person))}</b><span>${esc(job)}</span><span class="act">${esc(activityText(p))}</span></div></div>`;
  };
  /* What an employee's face is doing: Echo's activity for them in this meeting, and whether they hold the speaking floor. */
  const faceChannels = id => {
    const m = meet?.people.find(x => x.id === id), cp = call.participants.find(x => x.person === id);
    return activityChannels({ activity: m?.activity || "", callState: cp?.state, holdsFloor: meet?.speaker === id });
  };
  let faceNoted = false;
  function drawStage() {
    const people = call.participants, sharing = media.screen;
    keepSlots($("#stage", el), () => drawTiles(people, sharing));
    if ($$("[data-face-slot]", el).length) mountSlots($("#stage", el), faceChannels).then(() => holdSlots($("#stage", el), !voice.facesOn)).catch(err => { if (!faceNoted) { faceNoted = true; toast(loadError() || err.message); } });
    $("#cCount", el).textContent = people.filter(p => p.state === "joined").length;
    $$("[data-attn]", el).forEach(b => b.onclick = async () => {
      try { const r = await api(`/meetings/${mid}/attention`, { method: "POST", body: { person: b.dataset.attn } }); toast(r.note || `${fullName(b.dataset.attn)} was asked for their attention.`); } catch (err) { toast(err.message); }
    });
  }
  function drawTiles(people, sharing) {
    $("#stage", el).className = "stage" + (sharing ? " presenting" : "") + ` n${Math.min(people.length, 6)}`;
    $("#stage", el).innerHTML = `${sharing ? `<div class="tile2 present"><video class="tvid" id="screenVideo" autoplay muted playsinline></video><div class="tname"><b>You are presenting</b><span>Only on this screen</span></div></div>` : ""}
      <div class="tiles">${people.map(tile).join("")}</div>`;
    if (sharing) $("#screenVideo", el).srcObject = media.screen;
    if (media.cam) $("#selfVideo", el).srcObject = media.cam;
  }
  function drawBar() {
    const set = (id, on, icon, label) => { const b = $(id, el); b.setAttribute("aria-pressed", String(on)); b.classList.toggle("on", on); $(".ci", b).innerHTML = icon; $(".cl", b).textContent = label; b.title = label; };
    set("#bMic", !!media.mic, media.mic ? ICON.mic : ICON.micOff, media.mic ? "Mute" : "Unmute");
    set("#bCam", !!media.cam, media.cam ? ICON.cam : ICON.camOff, media.cam ? "Stop Video" : "Start Video");
    set("#bShare", !!media.screen, ICON.share, media.screen ? "Stop Sharing" : "Share");
    set("#bSpk", voice.speakerOn, voice.speakerOn ? ICON.speaker : ICON.speakerOff, voice.speakerOn ? "Speaker On" : "Speaker Off");
    for (const [id, which] of [["#bChat", "chat"], ["#bWords", "words"], ["#bPeople", "people"]]) { const on = view.open && view.panel === which; $(id, el).classList.toggle("on", on); $(id, el).setAttribute("aria-pressed", String(on)); }
    const mic = $("#cMic", el);
    mic.textContent = media.mic ? "● Microphone on" : "Microphone off";
    mic.className = "pill " + (media.mic ? "st-blocked recdot" : "");
  }
  function drawHeader() {
    const t = meet?.transcript, mine = me();
    const chip = $("#cTr", el);
    chip.textContent = !t ? "Transcript" : t.active ? "Transcript On" : t.waiting_for.length ? `Transcript Off · waiting for ${t.waiting_for.map(id => id === S.me ? "you" : fullName(id)).join(", ")}` : "Transcript Off";
    chip.classList.toggle("on", !!t?.active);
    const faces = $("#cFaces", el), anyFace = call.participants.some(p => S.faces.has(p.person));
    faces.hidden = !anyFace;
    faces.textContent = voice.facesOn ? "Animated Faces On" : "Animated Faces Off";
    faces.classList.toggle("on", voice.facesOn);
    faces.title = voice.facesOn ? "Faces move while someone speaks. Click to show still portraits and stop drawing them." : "Faces are still portraits. Click to let them move.";
    chip.title = mine?.consent ? "You agreed to a written transcript. Click to stop." : "Agree to a written transcript. It is kept only while everyone agrees. Audio is never recorded.";
    const notes = [];
    if (!call.brain.connected) notes.push("Agents can't join or answer yet: no model is connected, so invited agents stay disconnected.");
    notes.push("Audio is never recorded. Your microphone is sent directly to the other people in this call, encrypted, and not through Echo. Your camera and screen stay on this device.");
    if (link.state === "reconnecting") notes.push(`Reconnecting call audio: ${link.detail}.`);
    else if (link.state === "closed") notes.push(`Call audio is off: ${link.detail}.`);
    else if (link.state === "blocked" || link.state === "error") notes.push(link.detail);
    $("#cNote", el).textContent = notes.join(" ");
  }
  function drawPeople() {
    const inCall = new Set(call.participants.filter(p => p.state === "invited" || p.state === "joined").map(p => p.person));
    const free = agentList().filter(a => !inCall.has(a.id)), max = meet?.max_people || 10;
    $("#cPeople", el).innerHTML = `<h3>In This Meeting <span class="muted small">${inCall.size} of ${max}</span></h3><ul class="plist">${call.participants.map(p => `<li>${avatar(p.person, "", false)}<span class="who"><b>${p.person === S.me ? "You" : esc(fullName(p.person))}</b>
        <small>${esc(S.byId.get(p.person)?.job_title || "")} · ${esc(activityText(p))}</small></span>
        ${host() && p.person !== S.me && p.person !== call.started_by && (p.state === "joined" || p.state === "invited") ? `<button class="btn quiet" type="button" data-remove="${esc(p.person)}">Remove</button>` : ""}</li>`).join("")}</ul>
      <h3>Invite an Agent</h3>${free.length && inCall.size < max ? `<ul class="plist">${free.map(a => `<li>${avatar(a.id, "", false)}<span class="who"><b>${esc(a.name)}</b><small>${esc(a.job_title)}</small></span>
        <button class="btn quiet" type="button" data-invite="${esc(a.id)}">Invite</button></li>`).join("")}</ul>` : `<p class="muted small">${inCall.size >= max ? `A meeting holds ${max} people at most.` : "Every agent is already in this meeting."}</p>`}
      ${host() ? `<div class="acts"><button class="btn quiet danger" type="button" id="endAll">End Meeting for Everyone</button></div>` : ""}`;
    $$("[data-invite]", el).forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { call = await api(`/calls/${call.id}/invite`, { method: "POST", body: { person: b.dataset.invite }, key: newKey() }); refresh(true); toast(`${fullName(b.dataset.invite)} was invited.`); } catch (err) { toast(err.message); b.disabled = false; }
    });
    $$("[data-remove]", el).forEach(b => b.onclick = async () => { try { call = await api(`/calls/${call.id}/remove`, { method: "POST", body: { person: b.dataset.remove } }); refresh(true); } catch (err) { toast(err.message); } });
    const end = $("#endAll", el);
    if (end) end.onclick = async () => { try { await api(`/calls/${call.id}/end`, { method: "POST" }); } catch (err) { toast(err.message); } finish("", true); };
  }
  function drawWords() {
    const t = meet?.transcript;
    $("#cWords", el).innerHTML = `<div class="twords"><p class="muted small">${t?.active ? "Everyone has agreed, so what is said is written down here." : "Not kept. A transcript is written only while everyone in the call has agreed. What you say still reaches the agents in the call."}
        ${canListen() ? "Speech recognition uses your browser's service; in Chrome the audio goes to Google to be turned into text. Echo never stores audio." : "This browser cannot do speech recognition. Type in Chat instead."}</p>
      <ul class="tlines">${voice.lines.map(l => `<li class="${l.kept === false ? "unkept" : ""}"><b>${esc(l.person === S.me ? "You" : fullName(l.person))}</b><p>${esc(l.text)}</p></li>`).join("")}
        ${voice.interim ? `<li class="interim"><b>You</b><p>${esc(voice.interim)}…</p></li>` : ""}</ul></div>`;
    const box = $("#cWords", el);
    box.scrollTop = box.scrollHeight;
  }
  function refresh(force = false) {
    const sig = JSON.stringify([call.participants, call.brain.connected, !!media.mic, !!media.cam, !!media.screen, voice.speakerOn, meet?.people, meet?.transcript, meet?.speaker]);
    if (!force && sig === signature) return;
    signature = sig;
    drawStage(); drawBar(); drawHeader(); drawPeople();
  }

  // --- the side panel -----------------------------------------------------------------------------------
  function showPanel(which, open = true) {
    view.open = open; view.panel = which;
    el.classList.toggle("withside", open);
    $("#cSide", el).hidden = !open;
    for (const [tab, pane, w] of [["#pChat", "#cChat", "chat"], ["#pWords", "#cWords", "words"], ["#pPeople", "#cPeople", "people"]]) { $(tab, el).setAttribute("aria-selected", String(which === w)); $(pane, el).hidden = which !== w; }
    const on = $(which === "chat" ? "#pChat" : which === "words" ? "#pWords" : "#pPeople", el), ind = $("#pInd", el);
    ind.style.width = on.offsetWidth + "px"; ind.style.transform = `translateX(${on.offsetLeft}px)`;
    drawBar();
    if (open) { store.set("panel", which); if (which === "words") drawWords(); }
  }
  for (const [btn, w] of [["#bChat", "chat"], ["#bWords", "words"], ["#bPeople", "people"]]) $(btn, el).onclick = () => showPanel(w, !(view.open && view.panel === w));
  for (const [tab, w] of [["#pChat", "chat"], ["#pWords", "words"], ["#pPeople", "people"]]) $(tab, el).onclick = () => showPanel(w);

  // --- the transcript and consent -------------------------------------------------------------------------
  $("#cTr", el).onclick = async () => {
    try { meet = { ...meet, transcript: await api(`/meetings/${mid}/consent`, { method: "POST", body: { transcript: !me()?.consent } }) }; await loadMeeting(); toast(me()?.consent ? "You agreed to a transcript. It starts when everyone has." : "You declined a transcript."); } catch (err) { toast(err.message); }
  };
  async function loadMeeting() { try { meet = await api(`/meetings/${mid}/state`); refresh(); if (view.open && view.panel === "words") drawWords(); } catch (_) { /* tried again next poll */ } }
  async function loadTranscript() {
    try {
      const r = await api(`/meetings/${mid}/transcript?after=${voice.transcriptCursor}`);
      if (r.items.length) {
        voice.lines = voice.lines.filter(l => l.kept === false);                          // what the server kept replaces the local copy of it
        for (const s of r.items) voice.lines.push({ person: s.person, text: s.text, kept: true });
        voice.transcriptCursor = r.next_cursor;
        if (view.open && view.panel === "words") drawWords();
      }
    } catch (_) { /* tried again next poll */ }
  }

  // --- speech: what you say goes to the meeting, what an agent says is spoken here ---------------------------------
  const interrupt = async () => { if (voice.speaking) faceSpeech.interrupt(mid, voice.agent); stopSpeaking(); voice.speaking = false; voice.rec?.resume(); try { await api(`/meetings/${mid}/speaking`, { method: "POST" }); } catch (_) { /* nobody was speaking */ } };
  function startRecognition() {
    if (!canListen()) { toast("This browser cannot do speech recognition, so agents only get what you type in Chat."); return; }
    voice.rec = listen(navigator.language || "en-US", {
      onSpeechStart: () => { if (!voice.sentStart) { voice.sentStart = true; interrupt(); } },
      onInterim: text => { voice.interim = text; if (view.open && view.panel === "words") drawWords(); },
      onFinal: async text => {
        voice.sentStart = false; voice.interim = "";
        try {
          const r = await api(`/meetings/${mid}/transcript`, { method: "POST", body: { text } });
          if (!r.stored) voice.lines.push({ person: S.me, text, kept: false });
        } catch (err) { toast(err.message); }
        if (view.open && view.panel === "words") drawWords();
      },
      onError: why => { toast(why); },
    });
    voice.rec?.start();
  }
  async function pollEvents() {
    if (dead) return;
    try {
      const r = await api(`/meetings/${mid}/events?after=${voice.eventCursor}`);
      voice.eventCursor = r.next_cursor;
      for (const ev of r.events) {
        if (ev.type === "cancel") { faceSpeech.interrupt(mid, voice.agent); stopSpeaking(); voice.speaking = false; voice.rec?.resume(); continue; }
        voice.lines.push({ person: ev.agent, text: ev.text, kept: undefined });
        if (view.open && view.panel === "words") drawWords();
        const done = () => { voice.speaking = false; voice.rec?.resume(); faceSpeech.end(mid, ev.token, ev.agent); api(`/meetings/${mid}/spoken`, { method: "POST", body: { agent: ev.agent, token: ev.token } }).catch(() => {}); };
        if (voice.speakerOn && canSpeak()) { voice.rec?.pause(); voice.loud = 0; voice.speaking = true; voice.agent = ev.agent; faceSpeech.begin(mid, ev.token, ev.agent); speak(ev.text, ev.voice, { onBoundary: () => faceSpeech.boundary(mid, ev.token), onEnd: done, onError: err => { toast(err.message); done(); } }); } else done();
      }
    } catch (_) { /* the next poll tries again */ }
    if (!dead) eventsTimer = setTimeout(pollEvents, 800);
  }

  // --- your own microphone, camera and screen -----------------------------------------------------------
  function startMeter(analyser) {
    const data = new Uint8Array(analyser.fftSize);
    const loop = () => {
      if (dead || !media.mic) return;
      analyser.getByteTimeDomainData(data);
      let peak = 0;
      for (const v of data) peak = Math.max(peak, Math.abs(v - 128));
      const level = Math.min(1, peak / 70);
      $(".tile2.self", el)?.style.setProperty("--lvl", level.toFixed(2));
      if (voice.speaking) { voice.loud = level > 0.35 ? voice.loud + 1 : 0; if (voice.loud > 10) { voice.loud = 0; interrupt(); } }     // talking over an agent cuts it off
      meter = requestAnimationFrame(loop);
    };
    loop();
  }
  async function toggleMic() {
    if (media.mic) {
      cancelAnimationFrame(meter); rtc.setMic(null); media.mic.ctx.close(); stop(media.mic.stream); media.mic = null; voice.rec?.stop(); voice.rec = null;
      api(`/meetings/${mid}/muted`, { method: "PUT", body: { muted: true } }).catch(() => {}); loadMeeting(); refresh(true); return;
    }
    try {
      const stream = await needMedia("getUserMedia")({ audio: { echoCancellation: true, noiseSuppression: true } });
      const ctx = new AudioContext(), analyser = ctx.createAnalyser();
      ctx.createMediaStreamSource(stream).connect(analyser);
      media.mic = { stream, ctx };
      rtc.setMic(stream);
      api(`/meetings/${mid}/muted`, { method: "PUT", body: { muted: false } }).catch(() => {}); loadMeeting();
      refresh(true);
      startMeter(analyser);
      startRecognition();
    } catch (err) { toast(mediaMessage(err, "microphone")); }
  }
  async function toggleCam() {
    if (media.cam) { stop(media.cam); media.cam = null; refresh(true); return; }
    try { media.cam = await needMedia("getUserMedia")({ video: { width: { ideal: 1280 }, height: { ideal: 720 } } }); refresh(true); } catch (err) { toast(mediaMessage(err, "camera")); }
  }
  async function toggleShare() {
    if (media.screen) { stop(media.screen); media.screen = null; refresh(true); return; }
    try {
      media.screen = await needMedia("getDisplayMedia")({ video: true });
      media.screen.getVideoTracks()[0].addEventListener("ended", () => { media.screen = null; if (!dead) refresh(true); });
      refresh(true);
    } catch (err) { toast(mediaMessage(err, "screen")); }
  }
  $("#cFaces", el).onclick = () => { voice.facesOn = !voice.facesOn; store.set("faces", voice.facesOn ? "1" : "0"); holdSlots($("#stage", el), !voice.facesOn); drawHeader(); };
  $("#bMic", el).onclick = toggleMic;
  $("#bCam", el).onclick = toggleCam;
  $("#bShare", el).onclick = toggleShare;
  $("#bSpk", el).onclick = () => { voice.speakerOn = !voice.speakerOn; store.set("speaker", voice.speakerOn ? "1" : "0"); if (!voice.speakerOn) { stopSpeaking(); voice.speaking = false; } refresh(true); };

  // --- keeping the call current, and leaving ------------------------------------------------------------
  function finish(message, notes = false) {
    if (dead) return;
    dead = true; active = null;
    clearTimeout(poller); clearTimeout(eventsTimer); clearInterval(clock); cancelAnimationFrame(meter);
    stopSpeaking(); voice.rec?.stop(); rtc.close();
    releaseSlots(el);
    media.mic?.ctx.close();
    [media.mic?.stream, media.cam, media.screen].forEach(stop);
    thread?.destroy();
    el.classList.remove("in"); el.classList.add("out");
    setTimeout(() => el.remove(), 260);
    if (message) toast(message);
    onClosed();
    if (notes && mid) setTimeout(() => openNotes(mid), 350);
  }
  async function leave() {
    $("#bLeave", el).disabled = true;
    try { await api(`/calls/${call.id}/leave`, { method: "POST" }); } catch (err) { toast(err.message); }
    finish("", true);
  }
  $("#bLeave", el).onclick = leave;
  async function poll() {
    if (dead) return;
    try {
      call = await api(`/calls/${call.id}`);
      if (!call.active) return finish(`The call ended. ${call.end_reason}`, true);
      await loadMeeting();
      refresh();
      if (meet?.transcript.active || voice.transcriptCursor) await loadTranscript();
    } catch (err) { if (/does not exist|ended/.test(err.message)) return finish(err.message, true); }
    poller = setTimeout(poll, 2500);
  }
  const started = new Date(call.started_at).getTime();
  clock = setInterval(() => { $("#cTime", el).textContent = mmss(Date.now() - started); }, 1000);
  $("#cTime", el).textContent = mmss(Date.now() - started);

  active = { focus: () => el.focus() };
  api(`/meetings/${mid}/muted`, { method: "PUT", body: { muted: true } }).catch(() => {});          // the microphone starts off
  refresh(true);
  await loadMeeting();
  showPanel(["people", "words"].includes(view.panel) ? view.panel : "chat", false);
  thread = await mountThread($("#cChat", el), call.chat_id, {
    placeholder: "Message the call", empty: "Nothing here yet. What you write during the call is kept in this call's own chat room, and stays after it ends.",
  });
  poller = setTimeout(poll, 2500);
  eventsTimer = setTimeout(pollEvents, 800);
}
