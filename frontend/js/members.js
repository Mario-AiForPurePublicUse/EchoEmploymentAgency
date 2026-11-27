import { api } from "./api.js";
import { S, agentList, avatar, person } from "./state.js";
import { $, $$, esc, toast } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";

const pickCard = (id, picked) => `<button type="button" class="pick" data-pick="${esc(id)}" aria-pressed="${picked}">${avatar(id, "sm")}
  <span><b>${esc(person(id)?.name || id)}</b><small>${esc(person(id)?.title || "")}</small></span><span class="ck" aria-hidden="true">✓</span></button>`;

/* Who is in a conversation. In a group chat Krish can add and remove agents here. */
export async function openMembers(cid, onChanged) {
  let ch;
  try { ch = await api(`/channels/${encodeURIComponent(cid)}`); } catch (err) { return toast(err.message); }
  const editable = ch.kind === "group" && !ch.archived;
  const heading = ch.kind === "board" ? "Who Is in the Board Room" : "Who Is in This Chat";

  const draw = () => {
    const room = ch.max - ch.members.length;
    const card = openDialog(`<div class="top"><div><h2>${heading}</h2>
        <div class="sub">${ch.members.length} of up to ${ch.max}. ${editable ? "" : ch.archived ? "This group chat is archived." : "This conversation has a fixed set of members."}</div></div>
        <button class="x" type="button" id="mbX" aria-label="Close">×</button></div>
      <div class="mgrid">${ch.people.map(m => `<div class="mb">${avatar(m.id)}<b>${esc(m.id === S.me ? "You" : m.name)}</b>
          <small>${esc(m.title || (m.kind === "human" ? "Person" : "Agent"))}</small>
          ${editable && m.id !== S.me ? `<button class="rm" type="button" data-rm="${esc(m.id)}" aria-label="Remove ${esc(m.name)}" title="Remove">×</button>` : ""}</div>`).join("")}
        ${editable && room > 0 ? `<button class="mb add" type="button" id="mbAdd"><span class="plus" aria-hidden="true">+</span><b>Add</b><small>An agent</small></button>` : ""}</div>
      <p class="hint">Everyone in a group reads every message. Someone added later sees the conversation from when they joined.</p>`,
      { label: heading });
    $("#mbX", card).onclick = closeDialog;
    $$("[data-rm]", card).forEach(b => b.onclick = async () => {
      try { ch = { ...ch, ...(await api(`/channels/${encodeURIComponent(cid)}/members`, { method: "POST", body: { remove: [b.dataset.rm] } })) }; draw(); onChanged?.(); }
      catch (err) { toast(err.message); }
    });
    const add = $("#mbAdd", card);
    if (add) add.onclick = pick;
  };

  const pick = () => {
    const have = new Set(ch.members), chosen = new Set(), room = ch.max - ch.members.length;
    const options = agentList().filter(a => !have.has(a.id));
    const card = openDialog(`<form id="adForm"><div class="top"><div><h2>Add to the Chat</h2><div class="sub">Up to ${room} more.</div></div>
        <button class="x" type="button" id="adX" aria-label="Close">×</button></div>
      ${options.length ? `<div class="picks">${options.map(a => pickCard(a.id, false)).join("")}</div>` : `<p class="hint">Every agent is already here.</p>`}
      <div class="acts"><button class="btn" type="submit" id="adGo" disabled>Add</button><button class="btn quiet" type="button" id="adBack">Back</button></div></form>`,
      { label: "Add to the Chat" });
    $("#adX", card).onclick = closeDialog;
    $("#adBack", card).onclick = draw;
    $$("[data-pick]", card).forEach(b => b.onclick = () => {
      const id = b.dataset.pick;
      if (chosen.has(id)) chosen.delete(id);
      else if (chosen.size < room) chosen.add(id);
      else return toast(`There is room for ${room} more.`);
      b.setAttribute("aria-pressed", chosen.has(id));
      $("#adGo", card).disabled = !chosen.size;
      $("#adGo", card).textContent = chosen.size ? `Add ${chosen.size}` : "Add";
    });
    $("#adForm", card).onsubmit = async e => {
      e.preventDefault();
      try { ch = { ...ch, ...(await api(`/channels/${encodeURIComponent(cid)}/members`, { method: "POST", body: { add: [...chosen] } })) }; draw(); onChanged?.(); toast("Added."); }
      catch (err) { toast(err.message); }
    };
  };

  draw();
}

/* Start a group chat: a name and the agents in it. */
export function newGroupDialog(onCreated) {
  const chosen = new Set();
  const max = 9;   // up to 10 in all, counting Krish
  const card = openDialog(`<form id="ngForm"><div class="top"><div><h2>New Group Chat</h2><div class="sub">Pick who is in it. Everyone in the group reads every message.</div></div>
      <button class="x" type="button" id="ngX" aria-label="Close">×</button></div>
    <label class="field">Name<input id="ngName" maxlength="80" required placeholder="What is it about?"></label>
    <div class="hint"><b>Agents</b></div>
    <div class="picks">${agentList().map(a => pickCard(a.id, false)).join("")}</div>
    <p class="hint">Up to 10 in all, counting you.</p>
    <div class="acts"><button class="btn" type="submit" id="ngGo" disabled>Start Group Chat</button><button class="btn quiet" type="button" id="ngNo">Cancel</button><span class="small muted" id="ngN"></span></div></form>`,
    { label: "New Group Chat" });
  const update = () => {
    $("#ngGo", card).disabled = !chosen.size || !$("#ngName", card).value.trim();
    $("#ngN", card).textContent = chosen.size ? `${chosen.size} chosen` : "";
  };
  $$("[data-pick]", card).forEach(b => b.onclick = () => {
    const id = b.dataset.pick;
    if (chosen.has(id)) chosen.delete(id);
    else if (chosen.size < max) chosen.add(id);
    else return toast("A group has up to 10 members, counting you.");
    b.setAttribute("aria-pressed", chosen.has(id));
    update();
  });
  $("#ngName", card).oninput = update;
  $("#ngX", card).onclick = $("#ngNo", card).onclick = closeDialog;
  $("#ngForm", card).onsubmit = async e => {
    e.preventDefault();
    try {
      const ch = await api("/channels", { method: "POST", body: { name: $("#ngName", card).value.trim(), members: [...chosen] } });
      closeDialog();
      toast(`“${ch.name}” is ready.`);
      onCreated(ch);
    } catch (err) { toast(err.message); }
  };
}
