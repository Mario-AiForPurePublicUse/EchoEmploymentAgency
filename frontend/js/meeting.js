import { api } from "./api.js";
import { S, avatar, can, fullName } from "./state.js";
import { $, $$, ago, dateTime, esc, newKey, notifyChange, toast } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";

const enc = encodeURIComponent;
const mins = s => (s >= 60 ? `${Math.round(s / 60)} min` : `${s} s`);
const TONE = { proposed: "st-active", confirmed: "st-completed", rejected: "st-cancelled" };

/* A meeting's notes: what was decided and proposed, for a person to review before they are final. Nothing proposed is final until a person says so. */
export async function openNotes(mid, onChange = () => {}) {
  let n;
  try { n = await api(`/meetings/${mid}`); } catch (err) { return toast(err.message); }
  const m = n.meeting, final = n.state === "final", names = id => (id ? fullName(id) : "Nobody yet");
  const row = i => `<li class="mitem"><div class="mt"><span>${esc(i.text)}</span><span class="muted small">${i.owner ? `For ${esc(names(i.owner))} · ` : ""}proposed by ${esc(names(i.proposed_by))}${i.reviewed_by ? ` · decided by ${esc(names(i.reviewed_by))}` : ""}</span></div>
      <span class="pill ${TONE[i.state]}">${esc({ proposed: "Proposed", confirmed: "Confirmed", rejected: "Rejected" }[i.state])}</span>
      ${!final && i.state === "proposed" ? `<button class="btn quiet" type="button" data-rev="${i.id}" data-d="confirm">Confirm</button><button class="btn quiet" type="button" data-rev="${i.id}" data-d="reject">Reject</button>` : ""}
      ${!final && i.state === "confirmed" && (i.kind === "task" || i.kind === "action") && !i.task_id ? `<button class="btn" type="button" data-task="${i.id}">Create Task</button>` : ""}
      ${i.task_id ? `<span class="small muted">Task made</span>` : ""}</li>`;
  const section = (title, items) => `<h3>${title}</h3>${items.length ? `<ul class="mlistx">${items.map(row).join("")}</ul>` : `<p class="muted small">None.</p>`}`;
  const card = openDialog(`<div class="top"><div><h2>${esc(m.title)} <span class="key">${esc(m.key)}</span></h2><div class="sub">${esc(dateTime(m.started_at))} · ${esc(mins(m.duration_seconds))}${m.active ? " · still running" : ""}</div></div>
      <button class="x" type="button" id="nX" aria-label="Close">×</button></div>
    <p class="muted small">${esc(n.generated)}</p>
    <div class="chips">${n.participants.map(p => `<span class="pill">${esc(p.name)}</span>`).join("")}${n.topics.length ? n.topics.map(t => `<span class="pill st-todo">${esc(t)}</span>`).join("") : ""}</div>
    ${section("Decisions", n.decisions)}${section("Action Items", n.action_items)}${section("Proposed Tasks", n.proposed_tasks)}${section("Open Questions", n.open_questions)}
    <h3>Approvals Needed</h3>${n.required_approvals.length ? `<ul class="plain">${n.required_approvals.map(a => `<li>${esc(a.action)}: ${esc(a.summary)}</li>`).join("")}</ul><p class="muted small">Decide these on Home. Being discussed here approved nothing.</p>` : `<p class="muted small">None waiting.</p>`}
    ${final ? `<div class="note locked"><b>Finalized</b>${n.final?.note ? `<p>${esc(n.final.note)}</p>` : ""}</div>` : m.active ? `<p class="note locked">The meeting is still running. Finalize its notes after it ends.</p>` : `
      <form id="nAdd" class="inline"><select id="nKind" aria-label="Kind">${Object.entries(S.vocab.meeting_item_kinds).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select>
        <input id="nText" maxlength="500" placeholder="Add something that was raised" aria-label="Text"><button class="btn quiet" type="submit">Add</button></form>
      <label class="field">Note <span class="muted small">Optional, kept with the final notes.</span><textarea id="nNote" rows="2" maxlength="2000"></textarea></label>
      <div class="acts"><button class="btn" type="button" id="nFinal" ${n.needs_review ? "disabled" : ""}>Finalize Notes</button>
        <span class="muted small">${n.needs_review ? `${n.needs_review} proposed item${n.needs_review === 1 ? "" : "s"} still need a decision.` : "Everything proposed has been decided."}</span></div>`}
    ${n.transcript_available ? `<div class="acts"><button class="btn quiet" type="button" id="nTr">Show Transcript</button></div><div id="nTrBody"></div>` : m.transcript_purged ? `<p class="muted small">The transcript was removed after ${m.retention_days} days. These notes stay.</p>` : ""}`, { label: "Meeting notes" });
  $("#nX", card).onclick = closeDialog;
  const redo = () => { closeDialog(); onChange(); notifyChange(); openNotes(mid, onChange); };
  $$("[data-rev]", card).forEach(b => b.onclick = async () => { try { await api(`/meetings/items/${b.dataset.rev}/review`, { method: "POST", body: { decision: b.dataset.d } }); redo(); } catch (err) { toast(err.message); } });
  $$("[data-task]", card).forEach(b => b.onclick = async () => { try { const r = await api(`/meetings/items/${b.dataset.task}/task`, { method: "POST", key: newKey() }); toast(`Task ${r.task.key} created.`); redo(); } catch (err) { toast(err.message); } });
  const add = $("#nAdd", card);
  if (add) add.onsubmit = async e => { e.preventDefault(); const text = $("#nText", card).value.trim(); if (!text) return; try { await api(`/meetings/${mid}/items`, { method: "POST", body: { kind: $("#nKind", card).value, text }, key: newKey() }); redo(); } catch (err) { toast(err.message); } };
  const fin = $("#nFinal", card);
  if (fin) fin.onclick = async () => { try { await api(`/meetings/${mid}/finalize`, { method: "POST", body: { text: $("#nNote", card).value } }); toast("Notes finalized."); redo(); } catch (err) { toast(err.message); } };
  const tr = $("#nTr", card);
  if (tr) tr.onclick = async () => {
    try {
      const r = await api(`/meetings/${mid}/transcript`);
      $("#nTrBody", card).innerHTML = `<ul class="tlines">${r.items.map(s => `<li><b>${esc(fullName(s.person))}</b> <span class="muted small">${esc(dateTime(s.at))}</span><p>${esc(s.text)}</p></li>`).join("") || `<li class="muted">No transcript was kept.</li>`}</ul>`;
      tr.hidden = true;
    } catch (err) { toast(err.message); }
  };
}

/* The Meetings tab of a room: its history, and what was agreed last time so a new call or a text conversation can carry on from it. */
export function mountMeetings(host, cid) {
  const state = { dead: false, shown: false, timer: null };
  host.innerHTML = `<div class="meets" id="mBody"><p class="empty">Loading meetings.</p></div>`;
  async function load() {
    if (state.dead || !state.shown) return;
    try {
      const r = await api(`/channels/${enc(cid)}/meetings`);
      if (state.dead) return;
      const last = r.resume;
      $("#mBody", host).innerHTML = `${last ? `<div class="note locked resume"><b>Last time, in ${esc(last.meeting.key)}</b>${last.decisions.length ? `<p class="small">Decided: ${last.decisions.filter(d => d.state === "confirmed").map(d => esc(d.text)).join("; ") || "nothing confirmed"}.</p>` : ""}
          ${last.open_questions.length ? `<p class="small">Still open: ${last.open_questions.map(d => esc(d.text)).join("; ")}.</p>` : ""}<p class="muted small">Pick up in the chat, or start a call. Only these notes carry over, never the earlier transcript.</p></div>` : ""}
        <ul class="meetlist">${r.items.map(m => `<li><button class="meetrow" type="button" data-mid="${m.id}"><span class="who"><b>${esc(m.title)}</b><small>${esc(m.key)} · ${esc(dateTime(m.started_at))} · ${esc(mins(m.duration_seconds))}${m.active ? " · running" : ""}</small>
            <small>${m.participants.map(p => esc(fullName(p))).join(", ")}</small></span>
          <span class="pill ${m.notes_state === "final" ? "st-completed" : m.notes_state === "draft" ? "st-active" : ""}">${esc({ final: "Final", draft: "Needs review", none: "In progress" }[m.notes_state])}${m.items_unreviewed ? ` · ${m.items_unreviewed} to review` : ""}</span></button></li>`).join("")
          || `<li class="empty">No meetings yet. Press Call to start one. Each call is kept here with its notes.</li>`}</ul>`;
      $$("[data-mid]", host).forEach(b => b.onclick = () => openNotes(Number(b.dataset.mid), load));
    } catch (err) { $("#mBody", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
    if (!state.dead && state.shown) state.timer = setTimeout(load, 8000);
  }
  return { show() { state.shown = true; load(); }, hide() { state.shown = false; clearTimeout(state.timer); }, destroy() { state.dead = true; state.shown = false; clearTimeout(state.timer); } };
}
