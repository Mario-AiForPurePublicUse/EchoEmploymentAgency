import { api } from "./api.js";
import { S, can, fullName } from "./state.js";
import { $, $$, ago, dateTime, enter, esc, notifyChange, skeleton, store, toast } from "./util.js";
import { ask, pill } from "./forms.js";
import { confirmDialog } from "./dialog.js";

const TABS = [["overview", "Overview"], ["development", "Development"], ["support", "Support"], ["releases", "Releases"], ["settings", "Settings"]];
const SEV = { critical: "st-blocked", high: "st-blocked", medium: "st-active", low: "st-todo" };
const DIST = { not_distributed: "st-cancelled", submitted: "st-active", in_review: "st-active", distributed: "st-completed", withdrawn: "st-blocked" };
const CONN = { not_connected: "st-cancelled", simulated: "st-waiting", connected: "st-completed", error: "st-blocked" };

/*
 * One product's workspace. Every product gets the same five tabs; what differs is its data. It shows what people recorded, with where each fact came from and how old it is,
 * and says "Not recorded" where nobody has recorded anything. Repository activity is never shown as a release.
 */
export async function mount(host, pid) {
  let tab = store.get("productTab", "overview"), dead = false, timer = null;
  const manage = can("products");
  host.innerHTML = `<section class="settings product"><div class="th" id="pHead"></div><div class="seg" role="group" aria-label="Product sections">${TABS.map(([k, l]) => `<button type="button" data-tab="${k}" aria-pressed="${k === tab}">${l}</button>`).join("")}</div><div id="pBody">${skeleton()}</div></section>`;
  enter($(".product", host));

  const fresh = s => !s ? `<span class="muted">Not recorded</span>` : `<b>${esc(s.value)}</b> <span class="muted small">${esc(s.source_label)}${s.origin ? ` · ${esc(s.origin)}` : ""} · checked ${esc(ago(s.checked_at))}</span> ${s.stale ? pill("Stale", "st-blocked") : ""} ${s.simulated ? pill("Simulated", "st-waiting") : ""} ${s.verification === "verified" ? pill("Verified", "st-completed") : ""}`;
  const act = async (fn, ok) => { try { await fn(); if (ok) toast(ok); notifyChange(); await draw(); } catch (err) { toast(err.message); } };

  async function head(p) {
    $("#pHead", host).innerHTML = `<span class="av lg" style="--c:${esc(p.color)}" aria-hidden="true">${p.icon ? `<img src="${esc(p.icon)}" alt="">` : esc(p.name.slice(0, 2).toUpperCase())}</span><div><h1>${esc(p.name)}</h1>
      <p class="lede nomargin">${esc(p.description)}</p></div><span class="chips">${pill(p.status_label, "st-active")}${pill(p.platform_label)}</span>`;
  }

  // ---- Overview ----------------------------------------------------------------------------------------------
  const overview = d => {
    const v = d.versions, a = d.audit_counts;
    return `<section class="ucard"><h2>Versions</h2><p class="sub">Three different things, kept apart. A new commit is not a release.</p>
      <dl class="facts wide"><dt>Development version</dt><dd>${fresh(v.development)}</dd><dt>Latest verified build</dt><dd>${fresh(v.latest_verified_build)}</dd>
        <dt>Distributed version</dt><dd>${v.distributed ? `<b>${esc(v.distributed.version)}</b> <span class="muted small">build ${esc(v.distributed.build || "—")} · ${esc(v.distributed.released_on || "")} · evidence recorded</span>` : `<span class="muted">Not recorded. Nothing has been recorded as distributed.</span>`}</dd>
        <dt>Production readiness</dt><dd>${fresh(d.readiness)}</dd></dl></section>
      <section class="ucard"><h2>Needs attention</h2>
        ${d.blockers.length ? `<ul class="plain">${d.blockers.map(b => `<li>${pill(b.severity, SEV[b.severity])} ${esc(b.text)} <span class="muted small">${b.kind === "audit" ? "audit finding" : "blocked task"}</span></li>`).join("")}</ul>` : `<p class="empty">No critical blockers are recorded.</p>`}
        <p class="muted small">Open findings: ${a.critical} critical, ${a.high} high, ${a.medium} medium, ${a.low} low${d.unreviewed_audits ? ` · ${d.unreviewed_audits} imported finding${d.unreviewed_audits === 1 ? "" : "s"} waiting for your review (Development)` : ""}.</p>
        ${d.pending_approvals.length ? `<h3>Pending approvals</h3><ul class="plain">${d.pending_approvals.map(x => `<li>${esc(x.summary)} <span class="muted small">${esc(x.class_label)}</span></li>`).join("")}</ul><p class="muted small">Decide them on <a href="#home">Home</a>.</p>` : ""}</section>
      <section class="ucard"><h2>Upcoming milestones</h2>${d.milestones.length ? `<ul class="plain">${d.milestones.map(m => `<li>${esc(m.title)} <span class="muted small">${m.due_at ? "due " + esc(m.due_at.slice(0, 10)) : "no date"}</span></li>`).join("")}</ul>` : `<p class="empty">No open milestones.</p>`}</section>
      <section class="ucard"><h2>Integrations</h2><p class="sub">None is connected to a live account. Records come from people, imported documents or simulation.</p>
        <table class="htable"><thead><tr><th>Source</th><th>State</th><th>Last checked</th></tr></thead><tbody>${d.integrations.map(i => `<tr><td>${esc(i.label)}</td><td>${pill(i.connection_label, CONN[i.connection])}</td><td class="muted">${i.last_checked ? esc(ago(i.last_checked)) : "Never"}</td></tr>`).join("")}</tbody></table></section>
      <section class="ucard"><h2>Recent activity</h2>${d.activity.length ? `<ul class="feed">${d.activity.map(x => `<li><span class="what">${esc(x.text)}</span><span class="when">${esc(dateTime(x.at))}</span></li>`).join("")}</ul>` : `<p class="empty">Nothing yet.</p>`}</section>`;
  };

  // ---- Development -------------------------------------------------------------------------------------------
  const development = d => `<section class="ucard"><div class="th"><h2>Tasks</h2>${manage ? `<button class="btn quiet" id="addTask" type="button">Add Task</button>` : ""}</div>
      ${d.tasks.length ? `<ul class="plain">${d.tasks.map(t => `<li>${pill(t.status.replace("_", " "), "st-" + t.status)} <a href="#tasks">${esc(t.title)}</a> <span class="muted small">${t.owner_id ? esc(fullName(t.owner_id)) : "no owner"}${t.due_at ? " · due " + esc(t.due_at.slice(0, 10)) : ""}${t.blocker ? " · " + esc(t.blocker) : ""}</span></li>`).join("")}</ul>` : `<p class="empty">No tasks for this product yet. They are the same tasks as on the Tasks screen, filtered to this product.</p>`}</section>
    <section class="ucard"><div class="th"><h2>Milestones</h2>${manage ? `<button class="btn quiet" id="addMile" type="button">Add Milestone</button>` : ""}</div>
      ${d.milestones.length ? `<ul class="plain">${d.milestones.map(m => `<li>${pill(m.status, m.status === "done" ? "st-completed" : "st-todo")} ${esc(m.title)} <span class="muted small">${m.due_at ? "due " + esc(m.due_at.slice(0, 10)) : ""}</span></li>`).join("")}</ul>` : `<p class="empty">None.</p>`}</section>
    <section class="ucard"><div class="th"><h2>Audit findings</h2>${manage ? `<span class="acts nomargin"><button class="btn quiet" id="addAudit" type="button">Add Finding</button><button class="btn quiet" id="impAudit" type="button">Import From a Document</button></span>` : ""}</div>
      <p class="sub">Imported findings count only after you have reviewed them. A finding is resolved only with evidence.</p>
      ${d.audits.length ? `<table class="htable"><tbody>${d.audits.map(a => `<tr><td>${pill(a.severity, SEV[a.severity])}</td><td><b>${esc(a.title)}</b><div class="muted small">${esc(a.source === "imported" ? `Imported from ${a.document || "a document"}${a.reviewed ? "" : " · not reviewed"}` : "Entered by a person")}${a.state !== "open" ? ` · ${esc(a.state)}: ${esc(a.evidence)}` : ""}</div></td>
          <td>${manage && !a.reviewed ? `<button class="btn quiet" data-review="${a.id}" data-accept="1" type="button">Attach</button> <button class="btn quiet" data-review="${a.id}" type="button">Discard</button>` : manage && a.state === "open" ? `<button class="btn quiet" data-resolve="${a.id}" type="button">Resolve</button>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">No findings recorded.</p>`}</section>
    <section class="ucard"><div class="th"><h2>Tests and CI</h2>${manage ? `<button class="btn quiet" id="addStatus" type="button">Record a Result</button>` : ""}</div>
      <dl class="facts wide"><dt>Test results</dt><dd>${fresh(d.tests)}</dd><dt>CI</dt><dd>${fresh(d.ci)}</dd><dt>Repository</dt><dd>${d.repository.url ? esc(d.repository.url) + (d.repository.branch ? ` <span class="muted small">branch ${esc(d.repository.branch)}</span>` : "") : `<span class="muted">Not set. Echo only keeps the link; it never reads or changes the repository.</span>`}</dd></dl></section>
    <section class="ucard"><h2>Assigned</h2>${d.responsibilities.length ? `<ul class="plain">${d.responsibilities.map(m => `<li><b>${esc(fullName(m.person_id))}</b> <span class="muted small">${esc(m.responsibility)}</span></li>`).join("")}</ul>` : `<p class="empty">Nobody is assigned yet (Settings).</p>`}</section>
    ${d.verified_changes.length ? `<section class="ucard"><h2>Recent verified changes</h2><ul class="feed">${d.verified_changes.map(x => `<li><span class="what">${esc(x.text)}</span><span class="when">${esc(dateTime(x.at))}</span></li>`).join("")}</ul></section>` : ""}`;

  // ---- Support -----------------------------------------------------------------------------------------------
  const support = d => `<section class="ucard"><div class="th"><h2>Tickets</h2><a class="btn quiet" href="#support">Open the Support Queue</a></div>
      <p class="muted small">${d.counts.queue} unresolved · ${d.counts.waiting} waiting on a customer · ${d.counts.features} feature requests in progress · ${d.counts.drafts} reply drafts · ${d.counts.failed} failed sends</p>
      ${d.items.length ? `<table class="htable"><thead><tr><th>Ref</th><th>Subject</th><th>Type</th><th>Status</th><th>Updated</th></tr></thead><tbody>${d.items.map(t => `<tr><td>${esc(t.key)}</td><td>${t.unread ? `<i class="udot" aria-label="Unread"></i>` : ""}${esc(t.subject)}</td><td>${esc(t.category_label)}</td><td>${esc(t.feature_label || t.status_label)}</td><td class="muted">${esc(ago(t.updated_at))}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">No tickets for this product.</p>`}</section>
    <section class="ucard"><h2>Acknowledgments</h2><p class="sub">Fixed thank-yous sent once per ticket. “Simulated” means nothing left Echo.</p>
      ${d.acknowledgments.length ? `<table class="htable"><tbody>${d.acknowledgments.map(a => `<tr><td>${esc(a.key)}</td><td>${esc(a.subject)}</td><td>${pill(a.state, a.state === "sent" ? "st-completed" : a.state === "failed" ? "st-blocked" : "st-todo")} ${a.mode === "simulated" ? pill("Simulated", "st-waiting") : ""}</td><td class="muted small">${a.error_stage ? esc(`[${a.error_stage}] ${a.error_code}: ${a.error_detail}`) : esc(a.sent_at ? ago(a.sent_at) : "not sent")}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">None yet.</p>`}</section>`;

  // ---- Releases ----------------------------------------------------------------------------------------------
  const releases = d => `<section class="ucard"><div class="th"><h2>Release history</h2>${manage ? `<button class="btn quiet" id="addRel" type="button">Record a Release</button>` : ""}</div>
      <p class="sub">This is ${esc(S.vocab ? "this product's" : "")} own history. Echo's own versions are on the <a href="#updates">Update Log</a>. A release is Distributed only with a person's approval for that exact version and evidence that it reached users.</p>
      ${d.items.length ? d.items.map(r => `<details class="rel" ${r.id === d.items[0].id ? "open" : ""}><summary><span class="ver">v${esc(r.version)}</span><span class="rt">build ${esc(r.build || "—")}</span><span class="muted small rd">${pill(r.distribution_label, DIST[r.distribution])} ${pill("Tests: " + r.test_label, r.test_status === "passing" ? "st-completed" : r.test_status === "failing" ? "st-blocked" : "st-cancelled")}</span></summary>
        <div class="relbody"><dl class="facts wide"><dt>Released</dt><dd>${r.released_on ? esc(r.released_on) : "Not distributed"}</dd><dt>Release notes</dt><dd>${esc(r.notes) || "—"}</dd><dt>Known limitations</dt><dd>${esc(r.limitations) || "None recorded"}</dd>
          <dt>Evidence</dt><dd>${esc(r.evidence) || "None"}</dd><dt>Approval</dt><dd>${r.approval_id ? `APR-${String(r.approval_id).padStart(4, "0")} (${esc(r.approval_status)})` : "Not requested"}</dd></dl>
          ${manage && r.distribution !== "distributed" ? `<div class="acts">${r.approval_status === "approved" ? `<button class="btn" data-dist="${r.id}" type="button">Record as Distributed</button>` : r.approval_id ? `<span class="muted small">${r.approval_status === "declined" ? "The release approval was declined." : "Waiting for your decision on Home."}</span>` : `<button class="btn quiet" data-ask="${r.id}" type="button" ${r.test_status === "passing" ? "" : "disabled title=\"Record passing test results first\""}>Request Release Approval</button>`}
            <button class="btn quiet" data-tests="${r.id}" type="button">Update Test Status</button></div>` : ""}</div></details>`).join("") : `<p class="empty">No releases recorded. Nothing is shown as released.</p>`}</section>`;

  // ---- Settings ----------------------------------------------------------------------------------------------
  const settings = d => {
    const p = d.product, prefs = d.prefs;
    return `<section class="ucard"><div class="th"><h2>Profile</h2>${manage ? `<button class="btn quiet" id="editProfile" type="button">Edit</button>` : ""}</div>
        <dl class="facts wide"><dt>Product id</dt><dd><code>${esc(p.id)}</code></dd><dt>Status</dt><dd>${esc(p.status_label)}</dd><dt>Platform</dt><dd>${esc(p.platform_label)}</dd><dt>Owner</dt><dd>${esc(fullName(p.owner_id))}</dd>
          <dt>Repository</dt><dd>${p.repository.url ? esc(p.repository.url) : "Not set"}</dd></dl></section>
      <section class="ucard"><div class="th"><h2>Support mailbox</h2>${manage ? `<button class="btn quiet" id="addRoute" type="button">Route Another Address</button>` : ""}</div>
        <p class="sub">Mail is matched to this product by the address it arrived at, never by what the message says.</p><ul class="plain">${d.routes.map(r => `<li><code>${esc(r)}</code></li>`).join("") || `<li class="empty">No address is routed here.</li>`}</ul></section>
      <section class="ucard"><h2>Automatic acknowledgments</h2><p class="sub">Mode: <b>${esc(d.ack_mode)}</b>. Off keeps them prepared, Simulated records them as sent without contacting anyone, Live sends them from the mailbox and needs your approval.</p>
        ${manage ? `<div class="acts"><button class="btn quiet" data-mode="off" type="button">Off</button><button class="btn quiet" data-mode="simulated" type="button">Simulated</button><button class="btn quiet" id="goLive" type="button">Request Live…</button></div>` : ""}
        <h3>Templates</h3>${d.templates.map(t => `<div class="note"><b>${esc(d.categories[t.category])}</b>: ${esc(t.subject)}<pre class="tplbody">${esc(t.body)}</pre>${manage ? `<button class="btn quiet" data-tpl="${esc(t.category)}" type="button">Edit</button>` : ""}</div>`).join("") || `<p class="empty">No templates, so nothing is acknowledged.</p>`}
        ${manage ? `<button class="btn quiet" id="addTpl" type="button">Add a Template</button>` : ""}</section>
      <section class="ucard"><div class="th"><h2>Monitoring integrations</h2>${manage ? `<button class="btn quiet" id="simulate" type="button">Run a Simulated Check</button>` : ""}</div>
        <table class="htable"><tbody>${d.integrations.map(i => `<tr><td>${esc(i.label)}</td><td>${pill(i.connection_label, CONN[i.connection])}</td></tr>`).join("")}</tbody></table><p class="muted small">Live read-only connections need credentials you approve separately. A simulated check is labelled everywhere and never counts as verified.</p></section>
      <section class="ucard"><div class="th"><h2>Who can open this product</h2>${manage ? `<button class="btn quiet" id="addMember" type="button">Assign Someone</button>` : ""}</div>
        <p class="sub">Administrators and the owner always can. Everyone else only if assigned.</p><ul class="plain">${d.members.map(m => `<li>${esc(fullName(m.person_id))} <span class="muted small">${esc(m.responsibility)}</span> ${manage ? `<button class="btn quiet" data-rm="${esc(m.person_id)}" type="button">Remove</button>` : ""}</li>`).join("") || `<li class="empty">Nobody assigned.</li>`}</ul></section>
      <section class="ucard"><h2>Notifications for this product</h2><div class="acts"><label class="inl">Lowest urgency<select id="nUrg">${["low", "normal", "high"].map(u => `<option ${u === prefs.min_urgency ? "selected" : ""}>${u}</option>`).join("")}</select></label>
        <label class="inl">Quiet from (UTC)<input id="nQs" value="${esc(prefs.quiet_start)}" placeholder="22:00" size="6"></label><label class="inl">to<input id="nQe" value="${esc(prefs.quiet_end)}" placeholder="07:00" size="6"></label>
        <button class="btn quiet" id="nSave" type="button">Save</button></div></section>`;
  };

  // ---- loading and binding --------------------------------------------------------------------------------------
  async function draw() {
    if (dead) return;
    const body = $("#pBody", host);
    try {
      const p = (await api("/products")).items.find(x => x.id === pid);
      if (!p) { body.innerHTML = `<p class="empty">You do not have access to this product, or it does not exist.</p>`; return; }
      await head(p);
      if (tab === "overview") body.innerHTML = overview(await api(`/products/${pid}/overview`));
      else if (tab === "development") body.innerHTML = development(await api(`/products/${pid}/development`));
      else if (tab === "support") body.innerHTML = support(await api(`/products/${pid}/support`));
      else if (tab === "releases") body.innerHTML = releases(await api(`/products/${pid}/releases`));
      else { const [s, prefs] = await Promise.all([api(`/products/${pid}/settings`), api(`/notifications/prefs?product=${pid}`)]); body.innerHTML = settings({ ...s, prefs }); }
      bind();
    } catch (err) { body.innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  }

  function bind() {
    const on = (id, fn) => { const el = $(id, host); if (el) el.onclick = fn; };
    on("#addTask", async () => { const v = await ask("Add Task", [{ name: "title", label: "Title", required: true, max: 200 }, { name: "description", label: "Description", type: "textarea" }, { name: "acceptance", label: "Acceptance criteria", type: "textarea", hint: "If you fill this in, the task needs evidence before review." }, { name: "due_at", label: "Due date", placeholder: "2026-12-31" }]); if (v) act(() => api("/tasks", { method: "POST", body: { title: v.title, description: v.description, acceptance: v.acceptance, due_at: v.due_at || null, product_id: pid } }), "Task added."); });
    on("#addMile", async () => { const v = await ask("Add Milestone", [{ name: "title", label: "Title", required: true }, { name: "due_at", label: "Due date", placeholder: "2026-12-31" }]); if (v) act(() => api("/milestones", { method: "POST", body: { title: v.title, product_id: pid, due_at: v.due_at || null } }), "Milestone added."); });
    on("#addAudit", async () => { const v = await ask("Add a Finding", [{ name: "title", label: "Finding", required: true }, { name: "severity", label: "Severity", type: "select", options: ["critical", "high", "medium", "low"].map(s => [s, s]), value: "medium" }, { name: "detail", label: "Detail", type: "textarea" }]); if (v) act(() => api(`/products/${pid}/audits`, { method: "POST", body: v }), "Finding added."); });
    on("#impAudit", async () => { const v = await ask("Import Audit Findings", [{ name: "document", label: "Document name", required: true, placeholder: "production-readiness-audit.md" }, { name: "text", label: "Findings, one per line", type: "textarea", rows: 8, required: true, hint: "Start a line with [critical], [high], [medium] or [low]. They wait for your review before they count." }], { ok: "Import" });
      if (v) act(() => api(`/products/${pid}/audits`, { method: "POST", body: { document: v.document, findings: v.text.split("\n").map(l => l.trim()).filter(Boolean).map(l => { const m = l.match(/^\[(critical|high|medium|low)\]\s*(.*)$/i); return { title: (m ? m[2] : l).slice(0, 200), severity: m ? m[1].toLowerCase() : "medium" }; }) } }), "Imported. Review them before they count."); });
    $$("[data-review]", host).forEach(b => b.onclick = () => act(() => api(`/audits/${b.dataset.review}/review`, { method: "POST", body: { accept: !!b.dataset.accept } }), b.dataset.accept ? "Attached to this product." : "Discarded."));
    $$("[data-resolve]", host).forEach(b => b.onclick = async () => { const v = await ask("Resolve a Finding", [{ name: "evidence", label: "Evidence", type: "textarea", required: true, hint: "What changed, and how you checked it." }], { ok: "Resolve" }); if (v) act(() => api(`/audits/${b.dataset.resolve}/resolve`, { method: "POST", body: v }), "Resolved."); });
    on("#addStatus", async () => { const v = await ask("Record a Result", [{ name: "kind", label: "What", type: "select", options: Object.entries(S.vocab.status_kinds || { tests: "Test results", ci: "CI", readiness: "Production readiness", development_version: "Development version", latest_build: "Latest build" }) }, { name: "value", label: "Value", required: true }, { name: "version", label: "Version" }, { name: "verified", label: "I verified this myself", type: "checkbox" }]);
      if (v) act(() => api(`/products/${pid}/status`, { method: "POST", body: { kind: v.kind, value: v.value, version: v.version, source: v.verified ? "verified" : "manual", verification: v.verified ? "verified" : "unverified" } }), "Recorded."); });
    on("#addRel", async () => { const v = await ask("Record a Release", [{ name: "version", label: "Version", required: true, placeholder: "1.0.0" }, { name: "build", label: "Build" }, { name: "notes", label: "Release notes", type: "textarea" }, { name: "limitations", label: "Known limitations", type: "textarea" }, { name: "test_status", label: "Tests", type: "select", options: [["unknown", "Not recorded"], ["not_run", "Not run"], ["passing", "Passing"], ["failing", "Failing"]] }], { ok: "Record" }); if (v) act(() => api(`/products/${pid}/releases`, { method: "POST", body: v }), "Recorded as not distributed."); });
    $$("[data-tests]", host).forEach(b => b.onclick = async () => { const v = await ask("Test Status", [{ name: "test_status", label: "Tests", type: "select", options: [["unknown", "Not recorded"], ["not_run", "Not run"], ["passing", "Passing"], ["failing", "Failing"]] }]); if (v) act(() => api(`/releases/${b.dataset.tests}`, { method: "PATCH", body: v }), "Updated."); });
    $$("[data-ask]", host).forEach(b => b.onclick = () => act(() => api(`/releases/${b.dataset.ask}/request-approval`, { method: "POST" }), "Approval requested. It is on Home."));
    $$("[data-dist]", host).forEach(b => b.onclick = async () => { const v = await ask("Record as Distributed", [{ name: "evidence", label: "Evidence", type: "textarea", required: true, hint: "What shows it reached users: the store page, the store's build number, a screenshot you checked." }], { ok: "Record" }); if (v) act(() => api(`/releases/${b.dataset.dist}/distributed`, { method: "POST", body: v }), "Recorded as distributed."); });
    on("#editProfile", async () => { const p = (await api("/products")).items.find(x => x.id === pid); const v = await ask("Edit Product", [{ name: "name", label: "Name", value: p.name, required: true }, { name: "description", label: "Description", type: "textarea", value: p.description }, { name: "status", label: "Status", type: "select", value: p.status, options: Object.entries(S.vocab.product_status || {}) }, { name: "url", label: "Repository link", value: p.repository.url || "" }, { name: "branch", label: "Branch", value: p.repository.branch || "" }]);
      if (v) act(() => api(`/products/${pid}`, { method: "PATCH", body: { name: v.name, description: v.description, status: v.status, repository: { url: v.url, branch: v.branch } } }), "Saved."); });
    on("#addRoute", async () => { const v = await ask("Route a Mailbox Address", [{ name: "address", label: "Address", required: true, placeholder: "support@example.com" }]); if (v) act(() => api(`/products/${pid}/routes`, { method: "POST", body: v }), "Routed."); });
    $$("[data-mode]", host).forEach(b => b.onclick = () => act(() => api(`/products/${pid}/ack-mode`, { method: "PUT", body: { mode: b.dataset.mode } }), `Acknowledgments are ${b.dataset.mode}.`));
    on("#goLive", async () => { if (await confirmDialog("Ask to turn on live acknowledgments?", "Customers who write in would get a fixed thank-you from the support mailbox, with no one reading it first. This creates an approval request for you to decide on Home. Nothing is sent until you approve it and turn it on.", "Request")) act(() => api(`/products/${pid}/ack-live/request`, { method: "POST" }), "Requested. Decide it on Home, then turn it on here."); });
    const tpl = async (t = {}) => { const v = await ask(t.category ? "Edit Template" : "Add a Template", [{ name: "category", label: "Request type", type: "select", value: t.category || "feature_request", options: Object.entries(S.vocab.ticket_categories) }, { name: "subject", label: "Subject", value: t.subject || "", required: true }, { name: "body", label: "Body", type: "textarea", rows: 8, value: t.body || "", required: true, hint: "Use {reference} for the ticket number and {product} for the product name. Do not promise a feature will be built." }]); if (v) act(() => api(`/products/${pid}/templates/${v.category}`, { method: "PUT", body: { subject: v.subject, body: v.body } }), "Template saved."); };
    on("#addTpl", () => tpl());
    $$("[data-tpl]", host).forEach(b => b.onclick = async () => { const s = await api(`/products/${pid}/settings`); tpl(s.templates.find(t => t.category === b.dataset.tpl)); });
    on("#simulate", () => act(() => api(`/products/${pid}/integrations/simulate`, { method: "POST" }), "Simulated check recorded. It is labelled Simulated."));
    on("#addMember", async () => { const v = await ask("Assign Someone", [{ name: "person", label: "Person", type: "select", options: S.people.filter(p => p.origin !== "external").map(p => [p.id, p.name]) }, { name: "responsibility", label: "Responsibility" }]); if (v) act(() => api(`/products/${pid}/members/${v.person}`, { method: "PUT", body: { responsibility: v.responsibility } }), "Assigned."); });
    $$("[data-rm]", host).forEach(b => b.onclick = () => act(() => api(`/products/${pid}/members/${b.dataset.rm}`, { method: "DELETE" }), "Removed."));
    on("#nSave", () => act(() => api("/notifications/prefs", { method: "PUT", body: { product_id: pid, min_urgency: $("#nUrg", host).value, quiet_start: $("#nQs", host).value.trim(), quiet_end: $("#nQe", host).value.trim() } }), "Saved."));
  }

  $$("[data-tab]", host).forEach(b => b.onclick = () => { tab = b.dataset.tab; store.set("productTab", tab); $$("[data-tab]", host).forEach(x => x.setAttribute("aria-pressed", String(x === b))); draw(); });
  await draw();
  const tick = () => { timer = setTimeout(async () => { if (!/TEXTAREA|SELECT|INPUT/.test(document.activeElement?.tagName || "") && $("#scrim").hidden) await draw(); if (!dead) tick(); }, 15000); };
  tick();
  return { destroy() { dead = true; clearTimeout(timer); } };
}
