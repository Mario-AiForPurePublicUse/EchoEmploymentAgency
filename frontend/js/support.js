import { api } from "./api.js";
import { S, can } from "./state.js";
import { $, $$, ago, dateTime, enter, esc, notifyChange, skeleton, store, toast } from "./util.js";
import { confirmDialog } from "./dialog.js";
import { ask } from "./forms.js";

const VIEWS = [["queue", "Unresolved"], ["waiting", "Waiting on Customer"], ["review", "Unplaced"], ["resolved", "Resolved"], ["all", "All"]];
const NEXT = { submitted: ["under_review", "under_analysis"], under_review: ["under_analysis"], under_analysis: ["awaiting_human_approval"], approved: ["development"], development: ["testing"], testing: ["awaiting_release_approval", "development"], awaiting_release_approval: ["released", "testing"], blocked: ["under_review"], deferred: ["under_review"] };
const SIDE = ["blocked", "duplicate", "deferred", "cancelled"];
const OPEN = ["submitted", "under_review", "under_analysis", "awaiting_human_approval", "approved", "development", "testing", "awaiting_release_approval"];
const STAGES = ["submitted", "under_review", "under_analysis", "awaiting_human_approval", "approved", "development", "testing", "awaiting_release_approval", "released"];
const GATE = { awaiting_human_approval: "start_feature_development", awaiting_release_approval: "release_to_production" };
const FROM = { email: "Email", api: "AiNanban" };

/*
 * Support: one queue for email and the AiNanban API. Nothing is sent without a person approving it.
 * Everything customers write is untrusted text from outside: it is shown as plain text and never acted on.
 */
export async function mount(host) {
  let view = store.get("supportView", "queue"), category = "", tickets = [], current = null, dead = false, timer = null, overview = null;
  const admin = can("support");

  host.innerHTML = `<section class="support"><div class="th"><div><h1>Support</h1><p class="lede">Customer questions, bugs, feedback and feature requests, from email and from AiNanban, in one queue.</p></div></div>
    <div id="mbox">${skeleton()}</div>
    <div class="chats supportgrid"><aside class="rooms" aria-label="Tickets"><div class="rhead"><div class="seg" role="group" aria-label="Queue">${VIEWS.map(([k, l]) => `<button type="button" data-view="${k}" aria-pressed="${k === view}">${l}</button>`).join("")}</div></div>
        <div class="filters"><select id="sCat" aria-label="Category"><option value="">All categories</option>${Object.entries(S.vocab.ticket_categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></div>
        <div class="rlist" id="tlist"></div></aside><div class="rmain" id="tdetail"><p class="empty pad">Choose a ticket.</p></div></div></section>`;
  const grid = $(".supportgrid", host);
  enter($(".support", host));

  // --- the mailbox, said plainly -----------------------------------------------------------------------
  function drawMailbox() {
    const m = overview.mailbox, w = overview.worker, c = overview.counts;
    $("#mbox", host).innerHTML = `<div class="mailstat ${m.connected ? "ok" : "off"}"><div><b>Support mailbox <code>${esc(m.mailbox)}</code></b>
        <span class="pill ps-${m.connected ? "active" : "offline"}">${m.connected ? "Connected" : "Not connected"}</span>
        ${m.connected ? "" : `<p class="small">${esc(m.problem)}${m.needs.length ? ` It needs: ${m.needs.map(n => `<code>${esc(n)}</code>`).join(", ")}. Setup steps are in <code>docs/integrations/support-mailbox.md</code>.` : ""}</p>`}</div>
      <div class="small muted">${c.queue} unresolved · ${c.waiting} waiting on a customer · ${c.features} feature requests in progress${c.drafts ? ` · ${c.drafts} draft${c.drafts === 1 ? "" : "s"} to approve` : ""}${c.failed ? ` · <b>${c.failed} failed to send</b>` : ""}<br>
        Background worker ${w.enabled ? `runs every ${w.seconds} s${w.last_run ? `, last ${esc(ago(w.last_run))}` : ", has not run yet"}` : "is off"}.${w.last_error ? ` <span class="bad">Last problem: ${esc(w.last_error)}</span>` : ""}
        ${admin ? `<button class="btn quiet" id="pollNow" type="button">Check Now</button>` : ""}</div></div>`;
    const poll = $("#pollNow", host);
    if (poll) poll.onclick = async () => {
      poll.disabled = true;
      try { const r = await api("/support/poll", { method: "POST" }); toast(r.error ? r.error : `Checked the mailbox: ${r.created} new, ${r.replied} replies, ${r.sent} sent.`); await refresh(); } catch (err) { toast(err.message); }
      poll.disabled = false;
    };
  }

  // --- the list -------------------------------------------------------------------------------------------
  const tone = t => t.feature_stage ? "st-review" : { open: "st-active", in_progress: "st-active", waiting_on_customer: "st-todo", resolved: "st-completed", closed: "st-cancelled" }[t.status];
  function drawList() {
    $("#tlist", host).innerHTML = tickets.map(t => `<button class="rrow trow" type="button" data-id="${t.id}" aria-current="${t.id === current}"><span class="who"><b>${t.unread ? `<i class="udot" aria-label="Unread"></i>` : ""}${esc(t.subject)}</b>
        <small>${esc(t.key)} · ${esc(S.products.find(p => p.id === t.product_id)?.name || "Unplaced")} · ${esc(t.category_label)} · ${esc(t.feature_label || t.status_label)} · ${esc(FROM[t.source])}</small><small>${esc(t.preview)}</small></span><span class="when">${esc(ago(t.updated_at))}</span></button>`).join("")
      || `<p class="rnone">Nothing here. ${view === "queue" ? "Every ticket has been dealt with." : ""}</p>`;
    $$(".trow", host).forEach(b => b.onclick = () => open(Number(b.dataset.id)));
  }

  // --- one ticket -----------------------------------------------------------------------------------------
  const bubble = m => {
    const out = m.direction === "out", who = out ? "Support" : m.channel === "api" ? "AiNanban" : esc(m.sender || "Customer");
    const state = out ? ` <span class="pill st-${m.state === "sent" ? "completed" : m.state === "failed" ? "blocked" : "active"}">${esc({ draft: "Draft", approved: "Approved", sent: "Sent", failed: "Failed to send", discarded: "Discarded" }[m.state])}</span>` : "";
    return `<div class="tmsg ${out ? "out" : "in"} s-${esc(m.state)}"><div class="tmeta"><b>${who}</b>${state}<span class="muted small">${esc(dateTime(m.at))} · ${esc(m.channel)}</span></div>
      <div class="tbody">${esc(m.body)}</div>
      ${m.error ? `<p class="formerr">Could not be sent: ${esc(m.error)}</p>` : ""}
      ${admin && m.state === "draft" ? `<div class="acts"><button class="btn" type="button" data-approve="${m.id}">Approve and Send</button><button class="btn quiet" type="button" data-discard="${m.id}">Discard</button></div>` : ""}
      ${admin && m.state === "failed" ? `<div class="acts"><button class="btn" type="button" data-retry="${m.id}">Try Again</button><button class="btn quiet" type="button" data-discard="${m.id}">Discard</button></div>` : ""}</div>`;
  };

  function featureHtml(t) {
    const a = t.analysis, at = STAGES.indexOf(t.feature_stage), rejected = t.feature_stage === "rejected", editable = admin && ["submitted", "under_analysis"].includes(t.feature_stage);
    const gate = t.approvals.find(x => x.status === "pending");
    return `<section class="feat"><h3>Feature Request</h3>
      <ol class="stages" aria-label="Lifecycle">${STAGES.map((s, i) => `<li class="${rejected ? "" : i < at ? "done" : i === at ? "now" : ""}" ${i === at && !rejected ? 'aria-current="step"' : ""}>${esc(S.vocab.feature_label[s])}</li>`).join("")}</ol>
      ${rejected ? `<p class="pill st-blocked">Rejected</p>` : ""}
      <p class="muted small">Nothing is built until a person approves it, and nothing is released without a second, separate approval. Echo never commits, pushes or deploys: those are done by people, outside Echo.</p>
      ${a.duplicates?.length ? `<div class="note blocked"><b>Possible duplicates</b><ul class="plain">${a.duplicates.map(d => `<li>${esc(d.ticket)}: ${esc(d.subject)} (${Math.round(d.score * 100)}% alike)</li>`).join("")}</ul></div>` : ""}
      <form id="anForm"><label class="field">Feasibility<textarea id="anF" rows="2" ${editable ? "" : "disabled"}>${esc(a.feasibility || "")}</textarea></label>
        <label class="field">Privacy and Security<textarea id="anP" rows="2" ${editable ? "" : "disabled"}>${esc(a.privacy_security || "")}</textarea></label>
        <label class="field">Development Proposal<textarea id="anD" rows="3" ${editable ? "" : "disabled"}>${esc(a.proposal || "")}</textarea></label>
        <p class="muted small">${esc(a.note || "")}${a.prepared_by ? ` Last written by ${esc(a.prepared_by)}.` : ""}</p>
        ${editable ? `<div class="acts"><button class="btn quiet" type="submit">Save Analysis</button></div>` : ""}</form>
      ${gate && admin ? `<div class="note locked gatebox"><b>${esc(gate.action === "release_to_production" ? "A person must approve this release" : "A person must approve this feature before anything is built")}</b>
          <div class="acts"><button class="btn" type="button" data-gate="${gate.id}" data-decision="approve">Approve</button><button class="btn quiet" type="button" data-gate="${gate.id}" data-decision="decline">Decline</button></div></div>` : ""}
      ${admin && (NEXT[t.feature_stage] || OPEN.includes(t.feature_stage)) ? `<div class="acts">${(NEXT[t.feature_stage] || []).filter(to => to !== "approved" && to !== "rejected").map(to => `<button class="btn quiet" type="button" data-stage="${to}">Move to ${esc(S.vocab.feature_label[to])}</button>`).join("")}${OPEN.includes(t.feature_stage) ? SIDE.map(to => `<button class="btn quiet" type="button" data-stage="${to}">Mark ${esc(S.vocab.feature_label[to])}</button>`).join("") : ""}</div>` : ""}
    </section>`;
  }

  function drawTicket(t) {
    $("#tdetail", host).innerHTML = `<div class="tdet"><div class="thead"><div class="grow"><h2>${esc(t.subject)}</h2>
        <div class="small muted">${esc(t.key)} · ${esc(FROM[t.source])} · ${esc(t.requester)} · opened ${esc(ago(t.created_at))}</div></div>
        <button class="rback" id="tBack" type="button" aria-label="Back to the list">‹</button>
        <label class="inl">Product<select id="tProd" ${admin ? "" : "disabled"}>${t.product_id ? "" : `<option value="">Unplaced</option>`}${S.products.map(p => `<option value="${esc(p.id)}" ${p.id === t.product_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
        <label class="inl">Priority<select id="tPri" ${admin ? "" : "disabled"}>${S.vocab.priorities ? "" : ""}${["low", "normal", "high", "critical"].map(x => `<option ${x === t.priority ? "selected" : ""}>${x}</option>`).join("")}</select></label>
        <label class="inl">Owner<select id="tAsg" ${admin && t.product_id ? "" : "disabled"}><option value="">Nobody</option>${S.people.filter(p => p.origin !== "external" && (p.kind === "human" || ["approved", "active", "paused", "maintenance"].includes(p.lifecycle))).map(p => `<option value="${esc(p.id)}" ${p.id === t.assigned_to ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
        <label class="inl">Category<select id="tCat" ${admin ? "" : "disabled"}>${Object.entries(S.vocab.ticket_categories).map(([k, v]) => `<option value="${k}" ${k === t.category ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
        <label class="inl">Status<select id="tStat" ${admin ? "" : "disabled"}>${Object.entries(S.vocab.ticket_status).map(([k, v]) => `<option value="${k}" ${k === t.status ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label></div>
      <div class="tscroll">${t.review_reason ? `<div class="note blocked"><b>Held for review</b><p>${esc(t.review_reason)}</p>${admin ? `<div class="acts"><button class="btn quiet" type="button" data-hold="keep">Keep It as Its Own Ticket</button><button class="btn quiet" type="button" data-hold="merge">Add It to Another Ticket</button></div>` : ""}</div>` : ""}<p class="muted small untrusted">Everything below this line from a customer is untrusted text from outside. It is shown as written and never acted on.</p>
        ${t.messages.filter(m => m.state !== "discarded").map(bubble).join("")}
        ${admin ? `<form id="rForm" class="replybox"><label class="field">Draft a Reply<textarea id="rBody" rows="3" maxlength="8000" placeholder="Write the reply. It is only a draft: nothing is sent until you approve it."></textarea></label>
          <div class="acts"><button class="btn quiet" type="submit">Save Draft</button><span class="muted small">${t.source === "email" ? "Goes out from the support mailbox." : "Goes back to AiNanban."}</span></div></form>` : ""}
        ${t.feature_stage ? featureHtml(t) : ""}</div></div>`;
    grid.classList.add("showing");
    bindTicket(t);
  }

  function bindTicket(t) {
    const act = async (fn, ok) => { try { await fn(); if (ok) toast(ok); notifyChange(); await refresh(); await open(t.id, true); } catch (err) { toast(err.message); } };
    $("#tBack", host).onclick = () => grid.classList.remove("showing");
    $("#tCat", host).onchange = e => act(() => api(`/support/tickets/${t.id}`, { method: "PATCH", body: { category: e.target.value } }));
    $("#tStat", host).onchange = e => act(() => api(`/support/tickets/${t.id}`, { method: "PATCH", body: { status: e.target.value } }));
    $$("[data-hold]", host).forEach(b => b.onclick = async () => {
      let into = null;
      if (b.dataset.hold === "merge") {
        const v = await ask("Add to Which Ticket?", [{ name: "into", label: "Ticket number", type: "number", required: true, hint: "Only add it if you have checked that it really belongs there." }], { ok: "Add It" });
        if (!v) return;
        into = v.into;
      }
      act(() => api(`/tickets/${t.id}/review`, { method: "POST", body: { action: b.dataset.hold, into } }), "Done.");
    });
    const form = $("#rForm", host);
    if (form) form.onsubmit = e => { e.preventDefault(); const body = $("#rBody", host).value.trim(); if (body) act(() => api(`/support/tickets/${t.id}/draft`, { method: "POST", body: { body } }), "Draft saved. It has not been sent."); };
    $$("[data-approve]", host).forEach(b => b.onclick = async () => {
      if (await confirmDialog("Send this reply?", "Approving it authorizes sending it outside Echo, exactly as written. This is recorded as your approval and can only be used once.", "Approve and Send")) act(() => api(`/support/messages/${b.dataset.approve}/approve`, { method: "POST" }), "Approved. Sending now.");
    });
    $$("[data-discard]", host).forEach(b => b.onclick = () => act(() => api(`/support/messages/${b.dataset.discard}/discard`, { method: "POST" }), "Discarded."));
    $$("[data-retry]", host).forEach(b => b.onclick = () => act(() => api(`/support/messages/${b.dataset.retry}/retry`, { method: "POST" }), "Tried again."));
    $$("[data-stage]", host).forEach(b => b.onclick = async () => {
      let release_id = null;
      if (b.dataset.stage === "released") {                // a feature is released only against a release that was recorded as distributed, with evidence
        const done = t.product_id ? (await api(`/products/${t.product_id}/releases`)).items.filter(r => r.distribution === "distributed") : [];
        if (!done.length) { toast("Record the release as distributed first, in the product's Releases tab. It needs a release approval and evidence that it reached users."); return; }
        const v = await ask("Which release?", [{ name: "release", label: "Distributed release", type: "select", options: done.map(r => [r.id, `v${r.version} (build ${r.build || "—"}), ${r.released_on}`]) }], { ok: "Mark Released" });
        if (!v) return;
        release_id = Number(v.release);
      }
      act(() => api(`/support/tickets/${t.id}/stage`, { method: "POST", body: { to: b.dataset.stage, release_id } }), "Moved.");
    });
    $("#tProd", host).onchange = e => e.target.value && act(() => api(`/tickets/${t.id}/product`, { method: "POST", body: { product_id: e.target.value } }), "Placed in the product.");
    $("#tPri", host).onchange = e => act(() => api(`/tickets/${t.id}/priority`, { method: "POST", body: { priority: e.target.value } }));
    $("#tAsg", host).onchange = e => act(() => api(`/tickets/${t.id}/assign`, { method: "POST", body: { person: e.target.value || null } }), "Assigned.");
    $$("[data-gate]", host).forEach(b => b.onclick = () => act(() => api(`/approvals/${b.dataset.gate}/decision`, { method: "POST", body: { decision: b.dataset.decision, note: "" }, key: crypto.getRandomValues(new Uint8Array(12)).reduce((s, x) => s + x.toString(16).padStart(2, "0"), "") }), "Decision recorded."));
    const an = $("#anForm", host);
    if (an) an.onsubmit = e => { e.preventDefault(); act(() => api(`/support/tickets/${t.id}/analysis`, { method: "PUT", body: { feasibility: $("#anF", host).value, privacy_security: $("#anP", host).value, proposal: $("#anD", host).value } }), "Analysis saved."); };
  }

  async function open(id, keep = false) {
    current = id;
    $$(".trow", host).forEach(b => b.setAttribute("aria-current", String(Number(b.dataset.id) === id)));
    try { drawTicket(await api(`/support/tickets/${id}`)); } catch (err) { if (!keep) toast(err.message); }
  }

  async function refresh() {
    if (dead) return;
    try {
      [overview, tickets] = await Promise.all([api("/support/overview"), api(`/support/tickets?view=${view}${category ? `&category=${category}` : ""}`).then(r => r.items)]);
      drawMailbox(); drawList();
    } catch (err) { $("#mbox", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  }

  $$("[data-view]", host).forEach(b => b.onclick = () => { view = b.dataset.view; store.set("supportView", view); $$("[data-view]", host).forEach(x => x.setAttribute("aria-pressed", String(x === b))); refresh(); });
  $("#sCat", host).onchange = e => { category = e.target.value; refresh(); };
  await refresh();
  const tick = () => { timer = setTimeout(async () => { if (!/TEXTAREA|SELECT|INPUT/.test(document.activeElement?.tagName || "")) await refresh(); if (!dead) tick(); }, 8000); };
  tick();
  return { destroy() { dead = true; clearTimeout(timer); } };
}
