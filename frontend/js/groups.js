import { api } from "./api.js";
import { S, avatar, fullName, inConversations } from "./state.js";
import { $, $$, esc, newKey, toast } from "./util.js";
import { closeDialog, confirmDialog, openDialog } from "./dialog.js";

const MAX = 10;
const enc = encodeURIComponent;

/* Start a group chat: a name, and who is in it. Up to 10 people, counting you. */
export function newGroupDialog(onCreated) {
  const others = S.people.filter(p => p.id !== S.me && inConversations(p));
  const card = openDialog(`<form id="ngForm"><div class="top"><div><h2>New Group Chat</h2><div class="sub">A private conversation for you and up to ${MAX - 1} others. Everything said in it is kept.</div></div>
      <button class="x" type="button" id="ngX" aria-label="Close">×</button></div>
    <label class="field">Name<input id="ngName" maxlength="60" required placeholder="Launch plan"></label>
    <fieldset class="picks"><legend>Add People</legend>${others.map(p => `<label class="pickrow">${avatar(p.id, "sm", false)}<span class="who"><b>${esc(p.name)}</b><small>${esc(p.job_title)} · ${esc(p.employee_type)}</small></span>
        <input type="checkbox" name="m" value="${esc(p.id)}" ${others.length === 1 ? "checked" : ""}></label>`).join("")}</fieldset>
    <p class="hint" id="ngCount"></p><p class="formerr" id="ngErr" role="alert" hidden></p>
    <div class="acts"><button class="btn" type="submit" id="ngGo">Start Group</button><button class="btn quiet" type="button" id="ngNo">Cancel</button></div></form>`, { label: "New Group Chat" });
  const count = () => { const n = $$("[name=m]:checked", card).length; $("#ngCount", card).textContent = `You and ${n} ${n === 1 ? "other" : "others"}. A group can have ${MAX} people at most. Anyone added to the organization later appears here.`; };
  count();
  card.addEventListener("change", count);
  $("#ngX", card).onclick = $("#ngNo", card).onclick = closeDialog;
  const key = newKey();                       // a second click on Start Group sends the same request, so it makes one group
  $("#ngForm", card).onsubmit = async e => {
    e.preventDefault();
    const go = $("#ngGo", card), err = $("#ngErr", card);
    err.hidden = true; go.disabled = true;
    try {
      const ch = await api("/channels", { method: "POST", key, body: { name: $("#ngName", card).value, members: $$("[name=m]:checked", card).map(c => c.value) } });
      closeDialog();
      toast(`“${ch.name}” started.`);
      onCreated(ch);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; go.disabled = false; }
  };
}

/* Who is in a group chat, adding more people, and archiving it. */
export function membersDialog(ch, onChanged) {
  const free = S.people.filter(p => !ch.members.includes(p.id) && inConversations(p)), full = ch.members.length >= MAX;
  const card = openDialog(`<div class="top"><div><h2>${esc(ch.name)}</h2><div class="sub">${ch.members.length} of ${MAX} people${ch.archived ? " · Archived: it can be read but not written in" : ""}</div></div>
      <button class="x" type="button" id="mmX" aria-label="Close">×</button></div>
    <ul class="plist roomy">${ch.members.map(id => `<li>${avatar(id, "", true)}<span class="who"><b>${esc(fullName(id))}</b><small>${esc(S.byId.get(id)?.job_title || "")}</small></span></li>`).join("")}</ul>
    ${ch.archived ? "" : free.length && !full ? `<h3>Add Someone</h3><div class="inline"><select id="mmPick" aria-label="Add someone">${free.map(p => `<option value="${esc(p.id)}">${esc(p.name)} · ${esc(p.job_title)}</option>`).join("")}</select>
        <button class="btn quiet" type="button" id="mmAdd">Add</button></div>` : `<p class="hint">${full ? `A group can have ${MAX} people at most.` : "Everyone in the organization is already in this group. Anyone added later can be added here."}</p>`}
    <div class="acts"><button class="btn quiet" type="button" id="mmArch">${ch.archived ? "Restore Group" : "Archive Group"}</button></div>`, { label: "Group members" });
  $("#mmX", card).onclick = closeDialog;
  const add = $("#mmAdd", card);
  if (add) add.onclick = async () => {
    add.disabled = true;
    try { await api(`/channels/${enc(ch.id)}/members`, { method: "POST", body: { person: $("#mmPick", card).value }, key: newKey() }); closeDialog(); toast("Added."); onChanged(); }
    catch (err) { toast(err.message); add.disabled = false; }
  };
  $("#mmArch", card).onclick = async () => {
    if (!ch.archived && !(await confirmDialog("Archive this group?", "It stays here to read, but nobody can write in it until you restore it.", "Archive"))) return;
    try { await api(`/channels/${enc(ch.id)}/archived`, { method: "PUT", body: { archived: !ch.archived } }); closeDialog(); toast(ch.archived ? "Restored." : "Archived."); onChanged(); }
    catch (err) { toast(err.message); }
  };
}
