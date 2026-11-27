import { api } from "./api.js";
import { S, avatar, can, fullName, loadPeople, person } from "./state.js";
import { $, $$, ago, esc, toast } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";
import { closeDrawer, openDrawer } from "./drawer.js";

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
const link = id => `<button class="chip linkchip" type="button" data-profile="${esc(id)}">${esc(fullName(id))}</button>`;

/* Open a person's profile in the drawer. */
export async function openProfile(id) {
  let p, memory = [];
  try {
    p = await api(`/people/${encodeURIComponent(id)}`);
    if (p.kind === "agent") memory = (await api(`/memory?owner_id=${encodeURIComponent(id)}`)).items;
  } catch (err) { return toast(err.message); }
  render(p, memory);
}

function render(p, memory) {
  const admin = can("organization");
  const reports = S.people.filter(x => x.reports_to === p.id);
  const d = openDrawer(`<div class="dhead"><span class="key">Profile</span><button class="x" type="button" id="dX" aria-label="Close the profile">×</button></div>
    <div class="phero">${avatar(p.id, "xl", false)}
      <div><h2>${esc(p.name)}</h2><p class="muted">${esc(p.job_title)}</p>
        <div class="chips"><span class="pill">${esc(p.rank)}</span><span class="pill">${esc(p.employee_type)}</span><span class="pill ps-${esc(p.status)}">${esc(p.status_label)}</span></div></div></div>
    ${admin ? `<div class="acts"><button class="btn quiet" type="button" id="pEdit">Edit Profile</button>
      <button class="btn quiet" type="button" id="pPic">Change Picture</button>${p.picture ? `<button class="btn quiet" type="button" id="pNoPic">Remove Picture</button>` : ""}
      <input type="file" id="pFile" accept="image/png,image/jpeg,image/webp" hidden></div>` : ""}
    ${p.summary ? `<p class="psum">${esc(p.summary)}</p>` : ""}
    <h3>Reporting Line</h3>
    <p>${p.reports_to ? `Reports to ${link(p.reports_to)}` : "Sits at the top of the organization."}</p>
    ${reports.length ? `<p>Direct reports: ${reports.map(r => link(r.id)).join(" ")}</p>` : ""}
    <h3>Responsibilities</h3>${list(p.responsibilities)}
    <h3>Permissions</h3>${list(p.permissions)}
    ${p.kind === "agent" ? `<h3>Brain</h3><p>${p.model_id ? `<code>${esc(p.model_id)}</code>` : "No model chosen."} <span class="muted small">Change it in Settings.</span></p>
      <h3>Memory</h3>
      <p class="muted small">What ${esc(p.name)} keeps from one conversation to the next. Private notes can only be read by ${esc(p.name)} and ${esc(fullName(p.reports_to || p.id))}.
        Adding memories automatically from conversations is not connected yet, so for now they are added here.</p>
      <ul class="mem">${memory.map(m => `<li><div><span class="pill">${esc(m.kind)}</span> <span class="pill">${esc(m.scope === "private" ? "Private" : "Shared")}</span><p>${esc(m.text)}</p>
          <span class="muted small">${esc(ago(m.created_at))}</span></div>
          ${can("memory") ? `<button class="btn quiet" type="button" data-forget="${m.id}" aria-label="Forget this memory">Forget</button>` : ""}</li>`).join("") || `<li class="empty">Nothing in memory yet.</li>`}</ul>
      ${can("memory") ? `<form class="inline" id="memForm"><input id="memText" maxlength="500" placeholder="Add a note to memory" aria-label="Add a note to memory">
        <select id="memKind" aria-label="Type">${["note", "fact", "preference", "decision"].map(k => `<option value="${k}">${k[0].toUpperCase() + k.slice(1)}</option>`).join("")}</select>
        <select id="memScope" aria-label="Who can read it"><option value="private">Private</option><option value="shared">Shared</option></select>
        <button class="btn quiet" type="submit">Add</button></form>` : ""}` : ""}`, { label: `${p.name}'s profile` });

  $("#dX", d).onclick = closeDrawer;
  $("#dX", d).focus();
  const changed = async () => { await loadPeople(); window.dispatchEvent(new Event("echo:people-changed")); openProfile(p.id); };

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

function editDialog(p, done) {
  const card = openDialog(`<form id="epForm"><div class="top"><div><h2>Edit Profile</h2><div class="sub">Changes are written to the activity log.</div></div>
      <button class="x" type="button" id="epX" aria-label="Close">×</button></div>
    <label class="field">Job Title<input id="epTitle" maxlength="80" required value="${esc(p.job_title)}"></label>
    <div class="two"><label class="field">Rank<select id="epRank">${S.vocab.ranks.map(r => `<option ${r === p.rank ? "selected" : ""}>${esc(r)}</option>`).join("")}</select></label>
      <label class="field">Status<select id="epStatus">${Object.entries(S.vocab.presence).map(([k, v]) => `<option value="${k}" ${k === p.status ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label></div>
    <label class="field">About<input id="epAbout" maxlength="300" value="${esc(p.summary)}"></label>
    <label class="field">Responsibilities, one per line<textarea id="epResp" rows="6">${esc(p.responsibilities.join("\n"))}</textarea></label>
    <div class="acts"><button class="btn" type="submit">Save</button><button class="btn quiet" type="button" id="epNo">Cancel</button></div></form>`, { label: "Edit Profile" });
  $("#epX", card).onclick = $("#epNo", card).onclick = closeDialog;
  $("#epForm", card).onsubmit = async e => {
    e.preventDefault();
    try {
      await api(`/people/${encodeURIComponent(p.id)}`, { method: "PATCH", body: {
        job_title: $("#epTitle", card).value, rank: $("#epRank", card).value, status: $("#epStatus", card).value,
        summary: $("#epAbout", card).value, responsibilities: $("#epResp", card).value.split("\n") } });
      closeDialog();
      toast("Profile saved.");
      done();
    } catch (err) { toast(err.message); }
  };
}
