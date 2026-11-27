import { api } from "./api.js";
import { S, can, loadPeople } from "./state.js";
import { $, $$, esc, newKey, toast } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";

/* The two things an administrator does to the organization from a screen: add an agent, and promote someone. */

const changed = async () => { await loadPeople(); window.dispatchEvent(new Event("echo:people-changed")); };

/* Add an AI agent. It is onboarded the moment it is added. */
export async function addAgentDialog(onAdded) {
  let models = [];
  try { models = (await api("/models")).items.filter(m => m.selectable); } catch (err) { return toast(err.message); }
  const boss = S.byId.get(S.manager), levels = S.vocab.ranks.filter(r => r !== "Owner");
  const card = openDialog(`<form id="aaForm"><div class="top"><div><h2>Add an Agent</h2><div class="sub">It is onboarded straight away. Then the team fine-tunes it.</div></div>
      <button class="x" type="button" id="aaX" aria-label="Close">×</button></div>
    <label class="field">Name<input id="aaName" maxlength="60" required placeholder="Ana Lyst" autocomplete="off"></label>
    <label class="field">Job Title<input id="aaTitle" maxlength="80" required placeholder="Research Analyst" autocomplete="off"></label>
    <div class="two"><label class="field">Level<select id="aaRank">${levels.map(r => `<option ${r === "Analyst" ? "selected" : ""}>${esc(r)}</option>`).join("")}</select></label>
      <label class="field">Reports To<select id="aaBoss">${S.people.filter(p => p.origin !== "external").map(p => `<option value="${esc(p.id)}" ${p.id === boss?.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label></div>
    <label class="field">Model<select id="aaModel">${models.map(m => `<option value="${esc(m.id)}" ${m.id === boss?.model_id ? "selected" : ""}>${esc(m.label)}</option>`).join("")}</select></label>
    <label class="field">About<input id="aaAbout" maxlength="300" placeholder="Optional"></label>
    <div class="note locked onb"><b>What happens when you add it</b><ul class="plain"><li>It gets the base abilities every agent has.</li><li>A briefing about the organization is written into its memory.</li>
      <li>A task opens for its manager to bring it up to date and give it its abilities.</li><li>It starts Offline, because nothing runs it until a model is connected.</li></ul></div>
    <p class="formerr" id="aaErr" role="alert" hidden></p>
    <div class="acts"><button class="btn" type="submit" id="aaGo">Add and Onboard</button><button class="btn quiet" type="button" id="aaNo">Cancel</button></div></form>`, { label: "Add an agent" });
  $("#aaX", card).onclick = $("#aaNo", card).onclick = closeDialog;
  const key = newKey();                // a second click sends the same request, so it adds one agent
  $("#aaForm", card).onsubmit = async e => {
    e.preventDefault();
    const go = $("#aaGo", card), err = $("#aaErr", card);
    err.hidden = true; go.disabled = true;
    try {
      const p = await api("/people", { method: "POST", key, body: { name: $("#aaName", card).value, job_title: $("#aaTitle", card).value, rank: $("#aaRank", card).value,
        reports_to: $("#aaBoss", card).value, model_id: $("#aaModel", card).value || null, summary: $("#aaAbout", card).value } });
      closeDialog();
      toast(`${p.name} was added and onboarded.`);
      await changed();
      onAdded?.(p);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; go.disabled = false; }
  };
}

/* Promote someone to a higher level. It is announced on the board. */
export function promoteDialog(p, onDone) {
  const above = S.vocab.ranks.filter(r => r !== "Owner" && S.vocab.ranks.indexOf(r) < S.vocab.ranks.indexOf(p.rank));
  if (!above.length) return toast(`${p.name} is already at the highest level that can be promoted to.`);
  const card = openDialog(`<form id="prForm"><div class="top"><div><h2>Promote ${esc(p.name)}</h2><div class="sub">Now ${esc(p.rank)}. It is announced on the board for everyone to see and praise.</div></div>
      <button class="x" type="button" id="prX" aria-label="Close">×</button></div>
    <label class="field">New Level<select id="prRank">${above.map(r => `<option>${esc(r)}</option>`).join("")}</select></label>
    <label class="field">Why <span class="muted small">Optional. It is shown with the announcement.</span><textarea id="prNote" rows="3" maxlength="300" placeholder="Brought the plan in a week early."></textarea></label>
    <p class="formerr" id="prErr" role="alert" hidden></p>
    <div class="acts"><button class="btn" type="submit" id="prGo">Promote</button><button class="btn quiet" type="button" id="prNo">Cancel</button></div></form>`, { label: `Promote ${p.name}` });
  $("#prX", card).onclick = $("#prNo", card).onclick = closeDialog;
  const key = newKey();
  $("#prForm", card).onsubmit = async e => {
    e.preventDefault();
    const go = $("#prGo", card), err = $("#prErr", card);
    err.hidden = true; go.disabled = true;
    try {
      await api(`/people/${encodeURIComponent(p.id)}/promote`, { method: "POST", key, body: { to_rank: $("#prRank", card).value, note: $("#prNote", card).value } });
      closeDialog();
      toast(`${p.name} was promoted to ${$("#prRank", card)?.value || "the next level"}. It is on the announcement board.`);
      await changed();
      onDone?.();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; go.disabled = false; }
  };
}

export const canPromote = p => can("promote") && p.origin !== "external" && p.id !== S.me && p.rank !== "Owner" && S.vocab.ranks.indexOf(p.rank) > 1;
