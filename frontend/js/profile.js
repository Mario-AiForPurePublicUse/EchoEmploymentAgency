import { api } from "./api.js";
import { S, avatar, can, fullName, loadPeople } from "./state.js";
import { $, $$, ago, esc, toast } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";
import { closeDrawer, openDrawer } from "./drawer.js";
import { canPromote, promoteDialog } from "./people.js";
import { pill } from "./tasks.js";
import { canSpeak, preview, voices } from "./voice.js";
import { openCall } from "./call.js";
import { faceSlot, mountSlots, releaseDetached } from "./face.js";

/* Shrink a chosen photo to a 256 pixel square, so it is small enough to store and quick to show. */
function squareDataUrl(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file), img = new Image();
    img.onload = () => {
      const size = 256, canvas = document.createElement("canvas");
      canvas.width = canvas.height = size;
      const side = Math.min(img.width, img.height);
      canvas.getContext("2d").drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, size, size);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("That file could not be read as a picture. Try a PNG, JPEG or WebP image.")); };
    img.src = url;
  });
}

const list = items => items.length ? `<ul class="plain">${items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>` : `<p class="empty">Nothing listed.</p>`;
/* An internal AI agent: the kind that can take part in a voice call and has a voice. */
const canCall = p => p.kind === "agent" && p.origin !== "external" && p.id !== S.me;
const inConversations = p => ["approved", "active", "paused", "maintenance"].includes(p.lifecycle);       // a draft, suspended or retired employee cannot be called
const VOICE_ROWS = p => [["Provider", S.vocab.voice_providers[p.voice.provider]], ["Voice", p.voice.voice || "Automatic"], ["Language", p.voice.language], ["Speed", `${p.voice.speed}×`],
  ["Tone", S.vocab.voice_tones[p.voice.tone]], ["Style", S.vocab.voice_styles[p.voice.style]]];
const voiceHtml = p => `<h3>Voice</h3><dl class="facts">${VOICE_ROWS(p).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
  <div class="acts"><button class="btn quiet" type="button" id="pPreview" ${canSpeak() ? "" : "disabled"}>Preview Voice</button></div>
  <p class="muted small">How ${esc(p.name)} sounds. It is separate from the model: changing it changes nothing about what ${esc(p.name)} knows, can do or answers for.${canSpeak() ? "" : " This browser cannot play voices."}</p>`;
const link = id => `<button class="chip linkchip" type="button" data-profile="${esc(id)}">${esc(fullName(id))}</button>`;

/* Open a person's profile in the drawer. */
export async function openProfile(id) {
  let p, memory = [], onboarding = null;
  try {
    p = await api(`/people/${encodeURIComponent(id)}`);
    if (p.kind === "agent") memory = (await api(`/memory?owner_id=${encodeURIComponent(id)}`)).items;
    if (p.onboarding_task) onboarding = await api(`/tasks/${p.onboarding_task}`);
  } catch (err) { return toast(err.message); }
  render(p, memory, onboarding);
}

/* How far a new agent's onboarding has got: the automatic half is done, and the team works through the task for the rest. */
function onboardingHtml(p, task) {
  const done = task.children.filter(c => c.status === "completed").length;
  return `<h3>Onboarding</h3><ul class="onbl"><li class="ok">Base abilities given</li><li class="ok">Briefing on the organization added to memory</li>
    <li class="${task.status === "completed" ? "ok" : ""}">Fine-tuning by the team ${pill(task.status)} <a href="#tasks">${esc(task.key)}</a>
      <span class="muted small">${done} of ${task.children.length} sub tasks done. Bring ${esc(p.name)} up to date, then give them their abilities on this profile.</span></li></ul>`;
}

function render(p, memory, onboarding) {
  const admin = can("organization");
  const reports = S.people.filter(x => x.reports_to === p.id);
  const d = openDrawer(`<div class="dhead"><span class="key">Profile</span><button class="x" type="button" id="dX" aria-label="Close the profile">×</button></div>
    <div class="phero">${faceSlot(p.id, 96, "profile") || avatar(p.id, "xl", false)}
      <div><h2>${esc(p.name)}</h2><p class="muted">${esc(p.job_title)}</p>
        <div class="chips"><span class="pill">${esc(p.rank)}</span><span class="pill">${esc(p.employee_type)}</span><span class="pill ps-${esc(p.status)}">${esc(p.status_label)}</span></div></div></div>
    ${admin && p.origin !== "external" || canPromote(p) || canCall(p) ? `<div class="acts">${canCall(p) && inConversations(p) ? `<button class="btn" type="button" id="pVoiceCall">Voice Call</button>` : ""}${admin && p.origin !== "external" ? `<button class="btn quiet" type="button" id="pEdit">Edit Profile</button>
      <button class="btn quiet" type="button" id="pPic">Change Picture</button>${p.picture ? `<button class="btn quiet" type="button" id="pNoPic">Remove Picture</button>` : ""}
      <input type="file" id="pFile" accept="image/png,image/jpeg,image/webp" hidden>` : ""}${canPromote(p) ? `<button class="btn" type="button" id="pPromote">Promote</button>` : ""}</div>` : ""}
    ${p.summary ? `<p class="psum">${esc(p.summary)}</p>` : ""}
    ${p.email ? `<p class="small muted mailline">Email <code>${esc(p.email)}</code>: the shared support mailbox every Echo agent is linked with. Nothing is sent from it without a person's approval.</p>` : ""}
    <h3>Reporting Line</h3>
    <p>${p.origin === "external" ? "Linked from outside Echo. It reports to no one here; its owner in Echo is the administrator." : p.reports_to ? `Reports to ${link(p.reports_to)}` : "Sits at the top of the organization."}</p>
    ${reports.length ? `<p>Direct reports: ${reports.map(r => link(r.id)).join(" ")}</p>` : ""}
    <h3>Responsibilities</h3>${list(p.responsibilities)}
    <h3>Abilities</h3>${list(p.permissions)}
    ${p.fields.length ? `<h3>Details</h3><dl class="facts">${p.fields.map(f => `<dt>${esc(f.label)}</dt><dd>${esc(f.value)}</dd>`).join("")}</dl>` : ""}
    ${onboarding ? onboardingHtml(p, onboarding) : ""}
    ${canCall(p) ? voiceHtml(p) : ""}
    ${p.kind === "agent" ? `<h3>Brain</h3><p>${p.model_id ? `<code>${esc(p.model_id)}</code>` : "No model chosen."} <span class="muted small">Change it on the Usage screen.</span></p>
      <h3>Memory</h3>
      <p class="muted small">What ${esc(p.name)} keeps from one conversation to the next. Private notes can only be read by ${esc(p.name)} and ${esc(fullName(p.reports_to || p.id))}.
        Adding memories automatically from conversations is not connected yet, so for now they are added here.</p>
      <ul class="mem">${memory.map(m => `<li><div><span class="pill">${esc(m.kind)}</span> <span class="pill">${esc(m.scope === "private" ? "Private" : "Shared")}</span><p>${esc(m.text)}</p>
          <span class="muted small">${esc(ago(m.created_at))}</span></div>
          ${can("memory") ? `<button class="btn quiet" type="button" data-forget="${m.id}" aria-label="Forget this memory">Forget</button>` : ""}</li>`).join("") || `<li class="empty">Nothing in memory yet.</li>`}</ul>
      ${can("memory") ? `<form class="inline" id="memForm"><input id="memText" maxlength="500" placeholder="Add a note to memory" aria-label="Add a note to memory">
        <select id="memKind" aria-label="Type">${["note", "fact", "preference", "decision"].map(k => `<option value="${k}">${k[0].toUpperCase() + k.slice(1)}</option>`).join("")}</select>
        <select id="memScope" aria-label="Who can read it"><option value="private">Private</option><option value="shared">Shared</option></select>
        <button class="btn quiet" type="submit">Add</button></form>` : ""}` : ""}`, { label: `${p.name}'s profile`, closed: releaseDetached });

  if ($("[data-face-slot]", d)) mountSlots(d, () => ({})).catch(err => toast(err.message));              // the face moves in the profile; a failure is shown, and the still portrait stays
  $("#dX", d).onclick = closeDrawer;
  $("#dX", d).focus();
  const pv = $("#pPreview", d);
  if (pv) pv.onclick = () => preview(p.voice, p.name);
  const vc = $("#pVoiceCall", d);
  if (vc) vc.onclick = async () => {
    try { const ch = await api("/channels/direct", { method: "POST", body: { person: p.id } }); closeDrawer(); openCall(ch.id, ch); } catch (err) { toast(err.message); }
  };
  const changed = async () => { await loadPeople(); window.dispatchEvent(new Event("echo:people-changed")); openProfile(p.id); };

  if (canPromote(p)) $("#pPromote", d).onclick = () => promoteDialog(p, () => openProfile(p.id));
  if (admin) {
    $("#pEdit", d).onclick = () => editDialog(p, changed);
    $("#pPic", d).onclick = () => $("#pFile", d).click();
    $("#pFile", d).onchange = async e => {
      const file = e.target.files[0];
      if (!file) return;
      try {
        await api(`/people/${encodeURIComponent(p.id)}/picture`, { method: "PUT", body: { picture: await squareDataUrl(file) } });
        toast("Picture saved.");
        changed();
      } catch (err) { toast(err.message); }
    };
    const none = $("#pNoPic", d);
    if (none) none.onclick = async () => { try { await api(`/people/${encodeURIComponent(p.id)}/picture`, { method: "DELETE" }); changed(); } catch (err) { toast(err.message); } };
  }
  $$("[data-forget]", d).forEach(b => b.onclick = async () => {
    try { await api(`/memory/${b.dataset.forget}`, { method: "DELETE" }); toast("Forgotten."); openProfile(p.id); } catch (err) { toast(err.message); }
  });
  const form = $("#memForm", d);
  if (form) form.onsubmit = async e => {
    e.preventDefault();
    const text = $("#memText", d).value.trim();
    if (!text) return;
    try {
      await api("/memory", { method: "POST", body: { owner_id: p.id, text, kind: $("#memKind", d).value, scope: $("#memScope", d).value } });
      openProfile(p.id);
    } catch (err) { toast(err.message); }
  };
}

const MAX_DETAILS = 12;
const detailRow = (f = { label: "", value: "" }) => `<div class="frow"><input class="fl" maxlength="40" placeholder="Label" aria-label="Label" value="${esc(f.label)}">
  <input class="fv" maxlength="200" placeholder="Value" aria-label="Value" value="${esc(f.value)}"><button class="x" type="button" data-rm aria-label="Remove this detail" title="Remove">×</button></div>`;

/* Every part of a profile can be changed, an agent's as much as a person's. */
function editDialog(p, done) {
  const card = openDialog(`<form id="epForm"><div class="top"><div><h2>Edit Profile</h2><div class="sub">Changes are written to the activity log.</div></div>
      <button class="x" type="button" id="epX" aria-label="Close">×</button></div>
    <div class="two"><label class="field">Name<input id="epName" maxlength="60" required value="${esc(p.name)}"></label>
      <label class="field">Colour<span class="colorpick"><input id="epColor" type="color" value="${esc(p.color)}" aria-label="Colour"><code id="epHex">${esc(p.color)}</code></span></label></div>
    <label class="field">Job Title<input id="epTitle" maxlength="80" required value="${esc(p.job_title)}"></label>
    <div class="two"><label class="field">Level<select id="epRank">${S.vocab.ranks.map(r => `<option ${r === p.rank ? "selected" : ""}>${esc(r)}</option>`).join("")}</select></label>
      <label class="field">Status<select id="epStatus">${Object.entries(S.vocab.presence).map(([k, v]) => `<option value="${k}" ${k === p.status ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label></div>
    <label class="field">Reports To<select id="epBoss"><option value="">Nobody: the top of the organization</option>${S.people.filter(x => x.id !== p.id).map(x => `<option value="${esc(x.id)}" ${x.id === p.reports_to ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
    <label class="field">About<input id="epAbout" maxlength="300" value="${esc(p.summary)}"></label>
    <label class="field">Responsibilities, one per line<textarea id="epResp" rows="4">${esc(p.responsibilities.join("\n"))}</textarea></label>
    <label class="field">Abilities, one per line<textarea id="epCan" rows="4">${esc(p.permissions.join("\n"))}</textarea></label>
    <fieldset class="picks"><legend>Extra Details</legend><div id="epFields">${p.fields.map(detailRow).join("")}</div>
      <button class="btn quiet" type="button" id="epAdd">Add a Detail</button></fieldset>
    ${canCall(p) ? `<fieldset class="picks"><legend>Voice</legend>
      <div class="two"><label class="field">Provider<select id="epVProv">${Object.entries(S.vocab.voice_providers).map(([k, v]) => `<option value="${k}" ${k === p.voice.provider ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
        <label class="field">Voice<input id="epVName" list="epVoices" value="${esc(p.voice.voice)}" placeholder="Automatic"><datalist id="epVoices">${voices().map(v => `<option value="${esc(v.name)}">${esc(v.lang)}</option>`).join("")}</datalist></label></div>
      <div class="two"><label class="field">Language<input id="epVLang" value="${esc(p.voice.language)}" maxlength="20"></label>
        <label class="field">Speed <span class="muted small" id="epVSpeedN">${p.voice.speed}×</span><input id="epVSpeed" type="range" min="0.5" max="2" step="0.05" value="${p.voice.speed}"></label></div>
      <div class="two"><label class="field">Tone<select id="epVTone">${Object.entries(S.vocab.voice_tones).map(([k, v]) => `<option value="${k}" ${k === p.voice.tone ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
        <label class="field">Communication Style<select id="epVStyle">${Object.entries(S.vocab.voice_styles).map(([k, v]) => `<option value="${k}" ${k === p.voice.style ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label></div>
      <button class="btn quiet" type="button" id="epVPrev" ${canSpeak() ? "" : "disabled"}>Preview</button></fieldset>` : ""}
    <p class="formerr" id="epErr" role="alert" hidden></p>
    <div class="acts"><button class="btn" type="submit">Save</button><button class="btn quiet" type="button" id="epNo">Cancel</button></div></form>`, { label: "Edit Profile" });
  const voiceNow = () => ({ provider: $("#epVProv", card).value, voice: $("#epVName", card).value, language: $("#epVLang", card).value, speed: Number($("#epVSpeed", card).value), tone: $("#epVTone", card).value, style: $("#epVStyle", card).value });
  if (canCall(p)) {
    $("#epVSpeed", card).oninput = e => { $("#epVSpeedN", card).textContent = `${e.target.value}×`; };
    $("#epVPrev", card).onclick = () => preview(voiceNow(), $("#epName", card).value || p.name);
  }
  $("#epX", card).onclick = $("#epNo", card).onclick = closeDialog;
  $("#epColor", card).oninput = e => { $("#epHex", card).textContent = e.target.value.toUpperCase(); };
  const rows = () => $$(".frow", card);
  const syncAdd = () => { $("#epAdd", card).disabled = rows().length >= MAX_DETAILS; };
  $("#epAdd", card).onclick = () => { $("#epFields", card).insertAdjacentHTML("beforeend", detailRow()); rows().at(-1).querySelector("input").focus(); syncAdd(); };
  $("#epFields", card).onclick = e => { const b = e.target.closest("[data-rm]"); if (b) { b.closest(".frow").remove(); syncAdd(); } };
  syncAdd();
  $("#epForm", card).onsubmit = async e => {
    e.preventDefault();
    const err = $("#epErr", card);
    err.hidden = true;
    try {
      await api(`/people/${encodeURIComponent(p.id)}`, { method: "PATCH", body: {
        name: $("#epName", card).value, color: $("#epColor", card).value, job_title: $("#epTitle", card).value, rank: $("#epRank", card).value, status: $("#epStatus", card).value,
        reports_to: $("#epBoss", card).value || null, summary: $("#epAbout", card).value, responsibilities: $("#epResp", card).value.split("\n"), permissions: $("#epCan", card).value.split("\n"),
        fields: rows().map(r => ({ label: $(".fl", r).value, value: $(".fv", r).value })), ...(canCall(p) ? { voice: voiceNow() } : {}) } });
      closeDialog();
      toast("Profile saved.");
      done();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  };
}
