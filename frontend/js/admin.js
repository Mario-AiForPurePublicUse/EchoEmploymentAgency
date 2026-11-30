import { api } from "./api.js";
import { S, fullName } from "./state.js";
import { $, $$, ago, dateTime, enter, esc, notifyChange, skeleton, store, toast } from "./util.js";
import { ask, pill } from "./forms.js";
import { confirmDialog, openDialog, closeDialog } from "./dialog.js";
import { openWizard } from "./onboard.js";
import { appearanceMarkup, mountAppearance } from "./face-settings.js";
import { releaseSlots } from "./face.js";

const TABS = [["overview", "Overview"], ["employees", "Employees"], ["computing", "Computing"], ["models", "Models"], ["work", "Work"], ["products", "Products"], ["costs", "Costs"], ["access", "Access"], ["knowledge", "Knowledge"], ["security", "Security"]];
const LIFE = { draft: "st-cancelled", awaiting_qualification: "st-todo", awaiting_approval: "st-todo", approved: "st-review", active: "st-completed", paused: "st-active", maintenance: "st-active", suspended: "st-blocked", retired: "st-cancelled" };
const STATUS = { simulated: "st-waiting", blocked: "st-blocked", unavailable: "st-blocked", busy: "st-active", available: "st-completed", configured: "st-todo" };
const JOB = { queued: "st-todo", running: "st-active", awaiting_approval: "st-waiting", succeeded: "st-completed", failed: "st-blocked", cancelled: "st-cancelled", dead: "st-blocked", uncertain: "st-blocked" };
const MODEL = { discovered: "st-todo", quarantined: "st-blocked", verified: "st-review", approved: "st-completed", available: "st-completed", retired: "st-cancelled" };
const CH = { idle: "st-cancelled", busy: "st-active", muted: "st-waiting", paused: "st-waiting", stopped: "st-blocked" };

/* Administration: everything the owner needs to see about the workforce, the computers, the models, the work, the products and the system, in one place.
   It states what is configured, simulated, connected, verified, available, busy, unavailable or blocked, and shows no number nobody recorded. */
export async function mount(host) {
  let tab = store.get("adminTab", "overview"), data = null, dead = false, timer = null;
  host.innerHTML = `<section class="settings admin"><div class="th"><div><h1>Administration</h1><p class="lede" id="aLede">Loading…</p></div><button class="btn danger" id="eStop" type="button">Emergency Stop</button></div>
    <div class="seg" role="group" aria-label="Administration sections">${TABS.map(([k, l]) => `<button type="button" data-tab="${k}" aria-pressed="${k === tab}">${l}</button>`).join("")}</div><div id="aBody"></div></section>`;
  enter($(".admin", host));
  const act = async (fn, ok) => { try { const r = await fn(); if (ok) toast(typeof ok === "function" ? ok(r) : ok); notifyChange(); await load(); return r; } catch (err) { toast(err.message); } };

  const channelPills = e => Object.entries(e.channels).map(([k, c]) => `<span title="${esc(c.label)}: ${c.queued} queued, ${c.running} running">${pill(`${k} · ${c.state}`, CH[c.state])}</span>`).join(" ");

  // ---- tabs -----------------------------------------------------------------------------------------------------
  const overview = d => `<section class="ucard"><h2>Health</h2><table class="htable"><tbody>${d.health.checks.map(c => `<tr><td>${esc(c.name)}</td><td>${pill(c.ok ? "OK" : c.severity === "fail" ? "Failed" : "Warning", c.ok ? "st-completed" : c.severity === "fail" ? "st-blocked" : "st-active")}</td><td class="muted">${esc(c.detail)}</td></tr>`).join("")}</tbody></table></section>
    <section class="ucard"><h2>This installation</h2><dl class="facts wide"><dt>Echo</dt><dd>v${esc(d.version.version)} <span class="muted small">build ${esc(d.version.build)}</span></dd><dt>Database version</dt><dd>${d.version.schema_version}</dd><dt>API compatibility</dt><dd>${esc(d.version.api_compat)}</dd><dt>Harness format</dt><dd>${d.version.harness_schema_version}</dd>
      <dt>Faces</dt><dd>${d.faces.faces.approved || 0} approved${d.faces.faces.proposed ? `, ${d.faces.faces.proposed} proposed and waiting for you` : ""}. <span class="muted small">Face Engine ${esc(d.faces.engine)}, drawing with Open Bot Avatar ${esc(d.faces.upstream.version)}.</span></dd>
      <dt>Employees</dt><dd>${d.employees.length}, of which ${d.employees.filter(e => e.lifecycle === "active").length} active. <span class="muted small">None runs: no model is connected.</span></dd>
      <dt>Computing resources</dt><dd>${d.resources.length} registered, ${d.resources.filter(r => r.status === "available").length} available</dd><dt>Models</dt><dd>${d.models.length} recorded, ${d.models.filter(m => m.schedulable).length} approved for use</dd>
      <dt>Jobs</dt><dd>${Object.entries(d.jobs.counts).filter(([, n]) => n).map(([k, n]) => `${n} ${k.replace("_", " ")}`).join(", ") || "none"}${d.jobs.stopped ? ` ${pill("Execution stopped", "st-blocked")}` : ""}</dd>
      <dt>Usage (30 days)</dt><dd>${d.usage.agents.reduce((n, a) => n + a.runs, 0)} runs. <span class="muted small">${esc(d.usage.cost)}</span></dd><dt>Support mailbox</dt><dd>${d.mailbox.connected ? "Connected" : "Not connected"}</dd></dl></section>
    <section class="ucard"><h2>Waiting for you</h2>${d.approvals.length ? `<ul class="plain">${d.approvals.map(a => `<li>${esc(a.summary)} <span class="muted small">${esc(a.class_label)}</span></li>`).join("")}</ul><p class="muted small">Decide them on <a href="#home">Home</a>.</p>` : `<p class="empty">No approvals are pending.</p>`}
      ${d.blocked.jobs.length || d.blocked.tasks.length || d.blocked.acknowledgments.length ? `<h3>Blocked or failed</h3><ul class="plain">${d.blocked.jobs.map(j => `<li>${pill(j.state_label, JOB[j.state])} ${esc(j.key)} ${esc(j.title)} <span class="muted small">[${esc(j.error_stage)}] ${esc(j.error_code)}: ${esc(j.error_detail)}</span></li>`).join("")}${d.blocked.tasks.map(t => `<li>${pill("Blocked", "st-blocked")} TSK-${String(t.id).padStart(4, "0")} ${esc(t.title)} <span class="muted small">${esc(t.blocker)}</span></li>`).join("")}${d.blocked.acknowledgments.map(a => `<li>${pill("Failed", "st-blocked")} Acknowledgment ${a.ticket_id}: [${esc(a.error_stage)}] ${esc(a.error_code)}</li>`).join("")}</ul>` : ""}</section>
    <section class="ucard"><div class="th"><h2>Backups</h2><span class="acts nomargin"><button class="btn quiet" id="bk" type="button">Back Up Now</button></span></div><p class="sub">${d.backups.last ? `Last backup ${esc(ago(d.backups.last))}.` : "No backup has been made yet."} ${d.backups.hours ? `Scheduled every ${d.backups.hours} h.` : "Scheduled backups are off."} A backup is trusted only after it is restored and compared: use Check.</p>
      <table class="htable"><tbody>${d.backups.items.map(b => `<tr><td><code>${esc(b.name)}</code></td><td class="muted">${Math.round(b.bytes / 1024)} KB · ${esc(ago(b.at))}</td><td><button class="btn quiet" data-check="${esc(b.name)}" type="button">Check</button></td></tr>`).join("") || `<tr><td class="empty">None.</td></tr>`}</tbody></table></section>`;

  const employees = d => `<section class="ucard"><div class="th"><h2>Employees</h2><button class="btn" id="newEmp" type="button">New Employee</button></div>
      <p class="sub">Lifecycle is the owner's decision; availability is whether they can answer now. Voice, text and execution have separate states and controls. Activation is switched off in this release.</p>
      <div class="tablewrap"><table class="htable"><thead><tr><th>Employee</th><th>Lifecycle</th><th>Availability</th><th>Channels</th><th>Provider · model</th><th></th></tr></thead><tbody>${d.employees.map(e => `<tr><td><b>${esc(e.name)}</b><div class="muted small">${esc(e.job_title)} · ${esc(e.rank)}${e.department ? " · " + esc(e.department) : ""}<br><code>${esc(e.uid)}</code> · config v${e.config_version} · harness v${e.harness_version}</div></td>
        <td>${pill(e.lifecycle_label, LIFE[e.lifecycle])}${e.qualification_missing.length ? `<div class="muted small">${e.qualification_missing.length} qualification test${e.qualification_missing.length === 1 ? "" : "s"} to go</div>` : ""}</td><td>${esc(e.availability)}</td><td>${channelPills(e)}</td>
        <td>${esc(e.provider || "none")}<div class="muted small">${esc(e.model_id || "no model")}</div></td>
        <td><button class="btn quiet" data-emp="${esc(e.id)}" type="button">Manage</button></td></tr>`).join("")}</tbody></table></div></section>`;

  const computing = d => `<section class="ucard"><div class="th"><h2>Computing resources</h2><button class="btn" id="addDev" type="button">Add Computing Device</button></div>
      <p class="sub">A device is storage only until it reports a runtime. Phones come and go, so they only take background work. Tailscale membership alone grants nothing: you approve each device.</p>
      <div class="tablewrap"><table class="htable"><thead><tr><th>Device</th><th>State</th><th>Role</th><th>Capacity</th><th>Models</th><th></th></tr></thead><tbody>${d.resources.map(r => `<tr><td><b>${esc(r.name)}</b><div class="muted small">${esc(r.kind_label)}${r.os ? " · " + esc(r.os) : ""}${r.arch ? " " + esc(r.arch) : ""}${r.connectivity ? " · " + esc(r.connectivity) : ""}</div></td>
        <td>${pill(r.state_label, r.state === "approved" ? "st-completed" : r.state === "revoked" ? "st-blocked" : "st-todo")} ${pill(r.status, STATUS[r.status])}<div class="muted small">${esc(r.connection)}${r.last_heartbeat ? " · " + esc(ago(r.last_heartbeat)) : ""}</div></td>
        <td>${esc(r.role)}${r.intermittent ? `<div class="muted small">Intermittent</div>` : ""}</td><td>${r.ram_mb ? Math.round(r.ram_mb / 1024) + " GB RAM" : "—"}<div class="muted small">${r.running}/${r.concurrency} running${r.reserve_interactive ? `, ${r.reserve_interactive} reserved` : ""}</div></td>
        <td class="muted small">${r.models.map(m => esc(m.model_id) + (m.loaded ? " (loaded)" : "")).join(", ") || "none reported"}</td>
        <td>${r.state === "proposed" ? `<button class="btn" data-approve-res="${esc(r.id)}" type="button">Approve</button>` : ""} ${r.state !== "revoked" ? `<button class="btn quiet" data-revoke-res="${esc(r.id)}" type="button">Revoke</button>` : ""}</td></tr>`).join("") || `<tr><td class="empty">No devices registered.</td></tr>`}</tbody></table></div></section>
    <section class="ucard"><h2>Intelligence providers</h2><p class="sub">Declared is what the provider is documented to offer. Verified is what a test run proved. Emulated is what Echo supplies itself. Only the deterministic test provider is connected.</p>
      <div class="tablewrap"><table class="htable"><thead><tr><th>Provider</th><th>State</th><th>Declared</th><th>Verified</th><th>Emulated</th></tr></thead><tbody>${d.providers.map(p => `<tr><td>${esc(p.label)}</td><td>${pill(p.connected ? "Connected (test only)" : "Not connected", p.connected ? "st-waiting" : "st-cancelled")}</td><td class="muted small">${esc(p.declared.join(", ")) || "—"}</td><td class="muted small">${esc(p.verified.join(", ")) || "none"}</td><td class="muted small">${esc(p.emulated.join(", ")) || "none"}</td></tr>`).join("")}</tbody></table></div></section>`;

  const models = d => `<section class="ucard"><div class="th"><h2>Model registry</h2><span class="acts nomargin"><button class="btn quiet" id="impNas" type="button">Record the NAS Inventory You Reported</button><button class="btn quiet" id="addModel" type="button">Add a Model</button></span></div>
      <p class="sub">Echo never opens, loads, moves or deletes a model file: a record says where a file is and what people reported. Only Approved or Available models can be scheduled. Quarantined and retired ones never can.</p>
      <div class="tablewrap"><table class="htable"><thead><tr><th>Model</th><th>State</th><th>Where</th><th>Integrity</th><th></th></tr></thead><tbody>${d.registry.map(m => `<tr><td><b>${esc(m.name)}</b><div class="muted small">${esc(m.family || "")} ${esc(m.quantization || "")} ${m.licence ? "· " + esc(m.licence) : "· licence not recorded"}${m.source === "owner_reported" ? " · owner-reported" : ""}</div></td>
        <td>${pill(m.state_label, MODEL[m.state])}${m.state_reason ? `<div class="muted small">${esc(m.state_reason)}</div>` : ""}</td><td class="muted small">${esc(m.storage_id || "")} ${esc(m.path)}</td><td class="muted small">${esc(m.integrity)}${m.size_bytes ? ` · ${Math.round(m.size_bytes / 1048576)} MB` : ""}</td>
        <td><button class="btn quiet" data-model="${esc(m.id)}" type="button">Manage</button></td></tr>`).join("") || `<tr><td class="empty">The registry is empty.</td></tr>`}</tbody></table></div></section>
    <section class="ucard"><h2>Storage locations</h2><ul class="plain">${d.storage.map(s => `<li><b>${esc(s.label)}</b> <code>${esc(s.location)}</code> <span class="muted small">${esc(s.note)}</span></li>`).join("") || `<li class="empty">None recorded.</li>`}</ul></section>`;

  const work = d => `<section class="ucard"><h2>Jobs</h2><p class="sub">Durable work: claimed once, leased, retried a limited number of times, and never repeated blindly when its outcome is uncertain.</p>
      <div class="tablewrap"><table class="htable"><thead><tr><th>Job</th><th>State</th><th>Class</th><th>Owner</th><th>Failure</th><th></th></tr></thead><tbody>${d.jobs.recent.map(j => `<tr><td><b>${esc(j.key)}</b> ${esc(j.title)}<div class="muted small">${esc(j.channel)} · attempt ${j.attempts}/${j.max_attempts}${j.resource_id ? " · on " + esc(j.resource_id) : ""}</div></td><td>${pill(j.state_label, JOB[j.state])}</td><td class="muted small">${esc(j.workload_label)}</td><td>${esc(fullName(j.employee_id))}</td>
        <td class="muted small">${j.error_code ? esc(`[${j.error_stage}] ${j.error_code}: ${j.error_detail}`) : ""}</td><td>${j.state === "uncertain" ? `<button class="btn" data-reconcile="${j.id}" type="button">Reconcile</button>` : !["succeeded", "failed", "cancelled", "dead"].includes(j.state) ? `<button class="btn quiet" data-cancel="${j.id}" type="button">Cancel</button>` : ""}</td></tr>`).join("") || `<tr><td class="empty">No jobs yet. Nothing runs until an employee is active.</td></tr>`}</tbody></table></div></section>
    <section class="ucard"><h2>Delegations</h2>${d.delegations.length ? `<table class="htable"><tbody>${d.delegations.map(x => `<tr><td>${esc(fullName(x.requested_by))} → ${esc(fullName(x.assigned_to))}</td><td>${esc(x.objective)}</td><td>${pill(x.job_state || x.state, JOB[x.job_state] || "st-todo")}</td><td class="muted small">depth ${x.depth} · approval ${esc(x.approval_status.replace("_", " "))}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">None.</p>`}</section>`;

  const products = d => `<section class="ucard"><div class="th"><h2>Products</h2><button class="btn" id="addProd" type="button">Add Product</button></div><p class="sub">Each product has its own tab, built from the same parts.</p>
      <table class="htable"><tbody>${d.products.map(p => `<tr><td><a href="#product/${esc(p.id)}"><b>${esc(p.name)}</b></a></td><td>${esc(p.status)}</td><td class="muted small">${p.integrations.filter(i => i.connection !== "not_connected").length} of ${p.integrations.length} integrations have records</td></tr>`).join("")}</tbody></table></section>`;

  const knowledge = d => `<section class="ucard"><h2>Company knowledge</h2><p class="sub">Search what you may read. Knowledge an employee writes is only a proposal until you approve it, and approved is not the same as verified.</p>
      <form class="acts" id="kForm"><input id="kQ" placeholder="Search knowledge" aria-label="Search knowledge" size="32"><button class="btn quiet" type="submit">Search</button></form><div id="kOut"></div></section>
    <section class="ucard"><h2>Proposed, waiting for review</h2><div id="kProp">${skeleton()}</div></section>`;

  const security = d => `<section class="ucard"><h2>Security records</h2><p class="sub">Refused tools, pairing attempts, approvals of devices and models, lifecycle changes, and stops. Written once, never changed.</p>
      ${d.security.length ? `<ul class="feed logs">${d.security.map(a => `<li><span class="what">${esc(a.text)}</span><span class="when">${esc(dateTime(a.at))}</span></li>`).join("")}</ul>` : `<p class="empty">Nothing yet.</p>`}</section>
    <section class="ucard"><h2>Signed-in sessions</h2><ul class="sess">${d.sessions.map(s => `<li><div><b>${esc(s.agent || "A browser")}</b> <span class="muted small">${esc(s.user_login)} · ${esc(s.address)} · last active ${esc(ago(s.last_seen))}</span></div></li>`).join("")}</ul></section>`;

  const micro = n => (n / 1e6).toFixed(4);
  const costs = d => `<section class="ucard"><h2>Spending</h2><p class="sub">Nothing paid happens in this release: no paid provider is connected. These are the controls that must exist first. Each kind of figure stays on its own: a hold is not a cost, an estimate is not a report, and only an invoice you entered is invoiced.</p>
      <dl class="facts wide">${Object.entries(d.costs.kinds_micro).map(([k, n]) => `<dt>${esc(k[0].toUpperCase() + k.slice(1))}</dt><dd>${micro(n)}</dd>`).join("")}<dt>Open holds</dt><dd>${d.costs.open_reservations}</dd></dl>
      ${d.costs.paid_employees_without_an_approved_price.length ? `<p class="muted small">Employees on a paid provider with no approved price: ${d.costs.paid_employees_without_an_approved_price.map(p => `${esc(p.provider)} ${esc(p.model || "")}`).join(", ")}. They cannot spend.</p>` : ""}</section>
    <section class="ucard"><div class="th"><h2>Budgets</h2><button class="btn quiet" id="addBudget" type="button">Set a Budget</button></div>${d.costs.budgets.length ? `<table class="htable"><thead><tr><th>For</th><th>Period</th><th>Limit</th><th>Used or held</th></tr></thead><tbody>${d.costs.budgets.map(b => `<tr><td>${esc(b.scope)}${b.scope_id ? ` · ${esc(b.scope_id)}` : ""}</td><td>${esc(b.period)}</td><td>${micro(b.limit_micro)} ${esc(b.currency)}</td><td>${micro(b.used_micro)}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">No budget is set, so no paid work can start.</p>`}</section>
    <section class="ucard"><div class="th"><h2>Prices</h2><button class="btn quiet" id="addPrice" type="button">Record a Price</button></div><p class="sub">A price counts only after a person approves it, and only while that check is recent (90 days).</p>${d.costs.prices.length ? `<table class="htable"><thead><tr><th>Provider</th><th>Model</th><th>Per million tokens (in / out)</th><th>From</th><th>Source</th><th></th></tr></thead><tbody>${d.costs.prices.map(p => `<tr><td>${esc(p.provider)}</td><td>${esc(p.model)}</td><td>${micro(p.input_micro)} / ${micro(p.output_micro)} ${esc(p.currency)}</td><td>${esc(p.effective_from.slice(0, 10))}</td><td class="muted small">${esc(p.source)}</td><td>${p.approved_by ? pill(`Approved ${esc((p.verified_at || "").slice(0, 10))}`, "st-completed") : `<button class="btn quiet" data-approve-price="${p.id}" type="button">Approve</button>`}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">No price is recorded.</p>`}</section>`;
  const access = d => `<section class="ucard"><h2>Accounts</h2><p class="sub">Suspending an account ends all its sessions at once, closes its open call connections and revokes its media credentials. It cannot be done to yourself or to the last administrator.</p>
      <table class="htable"><tbody>${d.accounts.map(a => `<tr><td><b>${esc(a.name)}</b> <span class="muted small">${esc(a.login)} · ${esc(a.role)}</span></td><td>${a.suspended ? pill("Suspended", "st-blocked") : pill("Active", "st-completed")}</td><td>${a.suspended ? `<button class="btn quiet" data-resume-account="${esc(a.login)}" type="button">Let It Sign In</button>` : `<button class="btn quiet" data-suspend-account="${esc(a.login)}" type="button">Suspend</button>`}</td></tr>`).join("")}</tbody></table></section>
    <section class="ucard"><h2>Calls and audio</h2><p>${esc(d.media.note)}</p><p class="muted small">${d.health.checks.filter(c => c.name === "Call audio").map(c => esc(c.detail)).join("")}</p></section>
    <section class="ucard"><h2>Running commands (sandbox)</h2>${d.sandbox.available ? `<p>${pill("A verified boundary exists", "st-completed")} provider: ${esc(d.sandbox.provider)}.</p><ul class="plain">${d.sandbox.guarantees.map(g => `<li>${esc(g)}</li>`).join("")}</ul><p class="muted small">Limits: ${d.sandbox.limits.map(esc).join("; ")}.</p>
        <p class="muted small">Approved programs: ${d.sandbox.executables.length ? d.sandbox.executables.map(e => `<code>${esc(e)}</code>`).join(", ") : "none, so nothing can run. Set ECHO_SANDBOX_EXECUTABLES to decide."}</p>` : `<p>${pill("Switched off", "st-blocked")} ${esc(d.sandbox.reason)}</p>`}
      ${d.sandbox.runs.length ? `<h3>Recent runs</h3><ul class="plain">${d.sandbox.runs.map(r => `<li>${esc(r.state)} · ${esc(r.started_at.slice(0, 16))} · <code>${esc(r.command.join(" ").slice(0, 100))}</code>${r.violations.length ? ` <span class="muted small">${esc(r.violations.join("; "))}</span>` : ""}</li>`).join("")}</ul>` : ""}</section>
    <section class="ucard"><h2>Repositories</h2><p class="sub">Read-only. Nothing is fetched until a person presses Refresh on a product.</p>${d.repositories.map(r => `<h3>${esc(r.name)}</h3>${r.sources.length ? `<ul class="plain">${r.sources.map(s => `<li><code>${esc(s.owner_repo)}</code> ${pill(s.freshness.state, s.freshness.state === "current" ? "st-completed" : "st-blocked")} <span class="muted small">${esc(s.freshness.why)}</span></li>`).join("")}</ul>` : `<p class="muted small">No repository registered.</p>`}`).join("")}</section>
    <section class="ucard"><h2>Support attachments</h2><p class="muted small">${d.attachments.stored} kept, ${d.attachments.quarantined} waiting in quarantine, ${d.attachments.rejected} refused. A kept file is not scanned by an antivirus engine; the built-in check covers type, structure and limits.</p></section>`;
  const VIEW = { overview, employees, computing, models, work, products, costs, access, knowledge, security };

  async function load() {
    if (dead) return;
    try {
      const [overviewData, registry] = await Promise.all([api("/admin/overview"), api("/registry/models")]);
      data = { ...overviewData, registry: registry.items, storage: registry.storage };
      const stop = $("#eStop", host), on = data.jobs.stopped;
      stop.textContent = on ? "Resume After Emergency Stop" : "Emergency Stop";
      stop.className = on ? "btn" : "btn danger";
      $("#aLede", host).textContent = `${on ? "EMERGENCY STOP IS ON. " : ""}${data.employees.length} employees, ${data.resources.length} computing resources, ${data.registry.length} models. ${data.health.ok ? "All checks pass." : `${data.health.failed.length} check${data.health.failed.length === 1 ? "" : "s"} failing.`}`;
      $("#aBody", host).innerHTML = VIEW[tab](data);
      bind();
      if (tab === "knowledge") loadProposed();
    } catch (err) { $("#aBody", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  }

  async function loadProposed() {
    const box = $("#kProp", host);
    try {
      const { items } = await api("/knowledge/proposed");
      box.innerHTML = items.length ? `<ul class="plain">${items.map(k => `<li><b>${esc(k.title || k.category)}</b> ${esc(k.text)}<div class="muted small">By ${esc(fullName(k.created_by))} · ${esc(k.provenance.source || "")} · ${esc(ago(k.created_at))}</div>
        <div class="acts"><button class="btn" data-kapprove="${k.id}" type="button">Approve</button><button class="btn quiet" data-kreject="${k.id}" type="button">Reject</button></div></li>`).join("")}</ul>` : `<p class="empty">Nothing is waiting.</p>`;
      $$("[data-kapprove],[data-kreject]", box).forEach(b => b.onclick = () => act(() => api(`/knowledge/${b.dataset.kapprove || b.dataset.kreject}/review`, { method: "POST", body: { decision: b.dataset.kapprove ? "approve" : "reject" } }), "Recorded."));
    } catch (err) { box.innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  }

  // ---- actions --------------------------------------------------------------------------------------------------
  function bind() {
    const on = (id, fn) => { const el = $(id, host); if (el) el.onclick = fn; };
    on("#bk", () => act(() => api("/admin/backups", { method: "POST" }), r => `Backed up: ${r.rows} rows, checked.`));
    $$("[data-check]", host).forEach(b => b.onclick = async () => { try { const r = await api("/admin/backups/check", { method: "POST", body: { name: b.dataset.check } }); toast(r.ok ? `Restored and checked${r.differences.length ? `. Differs from the live database in: ${r.differences.map(x => x.table).join(", ")}` : ". It matches the live database."}` : `Failed: ${r.problem}`, 9000); } catch (err) { toast(err.message); } });
    on("#newEmp", () => openWizard(() => load()));
    $$("[data-emp]", host).forEach(b => b.onclick = () => manageEmployee(b.dataset.emp));
    on("#addDev", addDevice);
    on("#addBudget", async () => { const v = await ask("Set a Budget", [{ name: "scope", label: "For", type: "select", required: true, options: [["organization", "The whole organization"], ["product", "One product"], ["employee", "One employee"], ["task", "One task"]] }, { name: "scope_id", label: "Which one (not needed for the organization)", hint: "A product id, an employee id or a task number." },
      { name: "currency", label: "Currency", required: true, value: "USD" }, { name: "amount", label: "Limit, in whole currency units", type: "number", required: true }, { name: "period", label: "Over", type: "select", options: [["total", "All time"], ["month", "A month"], ["day", "A day"]] }], { ok: "Set It" });
      if (v) act(() => api("/admin/budgets", { method: "POST", body: { scope: v.scope, scope_id: v.scope_id || "", currency: v.currency, limit_micro: Math.round(Number(v.amount) * 1e6), period: v.period || "total" } }), "Budget set."); });
    on("#addPrice", async () => { const v = await ask("Record a Price", [{ name: "provider", label: "Provider", required: true, placeholder: "anthropic" }, { name: "model", label: "Model", required: true }, { name: "currency", label: "Currency", required: true, value: "USD" },
      { name: "input", label: "Per million input tokens", type: "number", required: true }, { name: "output", label: "Per million output tokens", type: "number", required: true }, { name: "effective_from", label: "Takes effect on (date)", required: true, placeholder: "2026-12-01T00:00:00Z" },
      { name: "source", label: "Where you read it", required: true, hint: "A page address or a document name. It is not trusted until you approve it." }], { ok: "Record It" });
      if (v) act(() => api("/admin/pricing", { method: "POST", body: { provider: v.provider, model: v.model, currency: v.currency, input_micro: Math.round(Number(v.input) * 1e6), output_micro: Math.round(Number(v.output) * 1e6), effective_from: v.effective_from, source: v.source } }), "Recorded. It is not in use until you approve it."); });
    $$("[data-approve-price]", host).forEach(b => b.onclick = async () => { if (await confirmDialog("Approve this price?", "Say yes only if you checked it against its source just now. Paid work is refused without an approved price.", "Approve")) act(() => api(`/admin/pricing/${b.dataset.approvePrice}/approve`, { method: "POST" }), "Approved."); });
    $$("[data-suspend-account]", host).forEach(b => b.onclick = async () => { const v = await ask(`Suspend ${b.dataset.suspendAccount}?`, [{ name: "reason", label: "Reason (kept in the log)" }], { ok: "Suspend" }); if (v) act(() => api(`/admin/accounts/${encodeURIComponent(b.dataset.suspendAccount)}/suspend`, { method: "POST", body: { reason: v.reason || "" } }), r => `Suspended. ${r.sessions_ended} sessions ended.`); });
    $$("[data-resume-account]", host).forEach(b => b.onclick = () => act(() => api(`/admin/accounts/${encodeURIComponent(b.dataset.resumeAccount)}/resume`, { method: "POST" }), "It can sign in again."));
    $$("[data-approve-res]", host).forEach(b => b.onclick = async () => { if (await confirmDialog("Approve this device?", "It will be able to report in and take the work you allow. It gets no other access to Echo or your network. You can revoke it at any time.", "Approve")) act(() => api(`/registry/resources/${b.dataset.approveRes}/approve`, { method: "POST", body: {} }), "Approved. The device can now collect its credential."); });
    $$("[data-revoke-res]", host).forEach(b => b.onclick = async () => { if (await confirmDialog("Revoke this device?", "Its credential stops working at once and any work it was running goes back in the queue.", "Revoke")) act(() => api(`/registry/resources/${b.dataset.revokeRes}/revoke`, { method: "POST" }), "Revoked."); });
    on("#impNas", async () => { if (await confirmDialog("Record the reported NAS inventory?", "This writes down the library and quarantine entries you reported, as Discovered or Quarantined. Echo does not open the NAS or read any file. Running it again adds nothing.", "Record")) act(() => api("/registry/import-reported", { method: "POST" }), r => `${r.added} models recorded.`); });
    on("#addModel", async () => { const v = await ask("Add a Model", [{ name: "name", label: "Name", required: true }, { name: "family", label: "Family" }, { name: "storage_id", label: "Storage", type: "select", options: [["", "None"], ...data.storage.map(s => [s.id, s.label])] }, { name: "path", label: "Path inside the storage" }, { name: "quantization", label: "Quantization" }, { name: "licence", label: "Licence" }]); if (v) act(() => api("/registry/models", { method: "POST", body: { ...v, storage_id: v.storage_id || null } }), "Recorded as Discovered."); });
    $$("[data-model]", host).forEach(b => b.onclick = () => manageModel(data.registry.find(m => m.id === b.dataset.model)));
    on("#addProd", async () => { const v = await ask("Add a Product", [{ name: "name", label: "Name", required: true }, { name: "id", label: "Identifier", required: true, placeholder: "my-app", hint: "Permanent. Lower-case letters, numbers and hyphens." }, { name: "platform", label: "Platform", type: "select", options: Object.entries(S.vocab.platforms) }, { name: "description", label: "Description", type: "textarea" }, { name: "support_address", label: "Support address", hint: "Optional. Mail to it is routed to this product." }]);
      if (v) { await act(() => api("/products", { method: "POST", body: v }), "Product added. It has its own tab."); window.dispatchEvent(new Event("echo:products-changed")); } });
    $$("[data-cancel]", host).forEach(b => b.onclick = () => act(() => api(`/jobs/${b.dataset.cancel}/cancel`, { method: "POST" }), "Cancelled, or asked to stop."));
    $$("[data-reconcile]", host).forEach(b => b.onclick = async () => { const v = await ask("Reconcile an Uncertain Job", [{ name: "outcome", label: "What actually happened?", type: "select", options: [["did_not_happen", "It did not happen"], ["happened", "It happened"]] }, { name: "note", label: "How you checked", type: "textarea", required: true }]); if (v) act(() => api(`/jobs/${b.dataset.reconcile}/reconcile`, { method: "POST", body: v }), "Reconciled."); });
    const kf = $("#kForm", host);
    if (kf) kf.onsubmit = async e => { e.preventDefault(); const out = $("#kOut", host); try { const { items } = await api(`/knowledge/search?q=${encodeURIComponent($("#kQ", host).value)}`); out.innerHTML = items.length ? `<ul class="plain">${items.map(k => `<li>${esc(k.text)}<div class="muted small">${esc(k.category)} · ${esc(k.scope)} · ${esc(k.verification)} · ${esc(k.provenance.source || "")}${k.version > 1 ? ` · version ${k.version}` : ""}</div></li>`).join("")}</ul>` : `<p class="empty">Nothing found.</p>`; } catch (err) { out.innerHTML = `<p class="empty">${esc(err.message)}</p>`; } };
  }

  async function addDevice() {
    try {
      const inv = await api("/devices/invites", { method: "POST" });
      const card = openDialog(`<div class="top"><div><h2>Add a Computing Device</h2><div class="sub">Single use. Expires in ${inv.minutes} minutes.</div></div><button class="x" type="button" id="dvX" aria-label="Close">×</button></div>
        <p>Give this code to the device's Echo bridge. It is shown once.</p><p class="codebox"><code>${esc(inv.code)}</code></p><p class="hint">Link for a QR code: <code>${esc(inv.link)}</code></p>
        <p class="note">The device connects to Echo; Echo never connects in or installs anything. It appears under Computing as Proposed, and nothing happens until you approve it. Downloading a model to a phone does not make it an inference server: it needs a compatible bridge app.</p>
        <div class="acts"><button class="btn" type="button" id="dvOk">Done</button></div>`, { label: "Add a Computing Device" });
      $("#dvX", card).onclick = $("#dvOk", card).onclick = () => { closeDialog(); load(); };
    } catch (err) { toast(err.message); }
  }

  async function manageEmployee(pid) {
    const e = data.employees.find(x => x.id === pid), full = await api(`/employees/${pid}`), vocab = await api("/employees");
    const next = vocab.next[e.lifecycle] || [];
    const card = openDialog(`<div class="top"><div><h2>${esc(e.name)}</h2><div class="sub">${esc(e.job_title)} · ${pill(e.lifecycle_label, LIFE[e.lifecycle])} · <code>${esc(e.uid)}</code></div></div><button class="x" type="button" id="meX" aria-label="Close">×</button></div>
      <h3>Qualification</h3><ul class="plain">${Object.entries(vocab.qualification_tests).map(([k, l]) => { const r = full.qualification.results[k]; return `<li>${esc(l)} ${r ? pill(`${r.state} (${r.method})`, r.state === "passed" ? (r.method === "simulated" ? "st-waiting" : "st-completed") : "st-blocked") : pill("not recorded", "st-cancelled")}${full.lifecycle === "awaiting_qualification" ? ` <button class="btn quiet" data-q="${esc(k)}" type="button">Record</button>` : ""}</li>`; }).join("")}</ul>
      <p class="muted small">Real model tests cannot run: no model is connected. A person can record a result they watched; a simulated check counts for approval but not for activation.</p>
      <h3>Move through the lifecycle</h3><div class="acts">${next.map(s => `<button class="btn quiet" data-to="${s}" type="button">${esc(vocab.lifecycle[s])}</button>`).join("") || "<span class='muted'>Retired. Nothing further.</span>"}
        ${e.lifecycle === "approved" ? `<span class="muted small">Activation: ${vocab.activation_enabled ? "enabled" : "switched off in this release. No model is connected."}</span>` : ""}</div>
      <h3>Controls</h3><p class="muted small">Each acts on one channel only. Muting voice does not stop work; stopping work does not end a call.</p>
      <div class="acts"><button class="btn quiet" data-ctl="${full.channel_state?.voice.muted ? "unmute" : "mute"}" type="button">${full.channel_state?.voice.muted ? "Unmute Voice" : "Mute Voice"}</button><button class="btn quiet" data-ctl="interrupt" type="button">Interrupt Voice</button>
        <button class="btn quiet" data-ctl="${full.channel_state?.execution.paused ? "resume" : "pause"}" type="button">${full.channel_state?.execution.paused ? "Resume Work" : "Pause Work"}</button><button class="btn danger" data-ctl="stop" type="button">Stop This Employee</button>${full.channel_state?.execution.stopped ? `<button class="btn quiet" data-ctl="clear_stop" type="button">Clear the Stop</button>` : ""}</div>
      <h3>Visual Appearance</h3>${appearanceMarkup()}
      <h3>Configuration history</h3><div id="meHist" class="muted small">Loading…</div>
      <div class="acts"><button class="btn quiet" type="button" id="meClose">Close</button></div>`, { label: e.name });
    $("#meX", card).onclick = $("#meClose", card).onclick = () => { releaseSlots(card); closeDialog(); load(); };
    mountAppearance($("#meFace", card), pid).catch(err => { $("#meFace", card).textContent = `Visual Appearance could not be loaded: ${err.message}`; });
    api(`/employees/${pid}/history`).then(h => { $("#meHist", card).innerHTML = `<ul class="plain">${h.items.slice(0, 8).map(x => `<li>v${x.version} · ${esc(x.change)} <span class="muted">by ${esc(fullName(x.actor))}, ${esc(ago(x.at))}</span></li>`).join("")}</ul>`; }).catch(() => {});
    const run = async (fn, ok) => { try { await fn(); toast(ok); closeDialog(); await load(); } catch (err) { toast(err.message); } };
    $$("[data-to]", card).forEach(b => b.onclick = () => run(() => api(`/employees/${pid}/lifecycle`, { method: "POST", body: { to: b.dataset.to } }), "Moved."));
    $$("[data-ctl]", card).forEach(b => b.onclick = () => run(() => api(`/employees/${pid}/controls`, { method: "POST", body: { action: b.dataset.ctl } }), "Done."));
    $$("[data-q]", card).forEach(b => b.onclick = async () => { closeDialog(); const v = await ask(`Record: ${vocab.qualification_tests[b.dataset.q]}`, [{ name: "state", label: "Result", type: "select", options: [["passed", "Passed"], ["failed", "Failed"]] }, { name: "method", label: "How it was checked", type: "select", options: [["manual", "A person watched it"], ["simulated", "A simulated check in Echo"]] }, { name: "note", label: "Note", type: "textarea" }]); if (v) { try { await api(`/employees/${pid}/qualification`, { method: "POST", body: { test: b.dataset.q, ...v } }); toast("Recorded."); } catch (err) { toast(err.message); } load(); } });
  }

  async function manageModel(m) {
    const card = openDialog(`<div class="top"><div><h2>${esc(m.name)}</h2><div class="sub">${pill(m.state_label, MODEL[m.state])} · ${esc(m.integrity)}</div></div><button class="x" type="button" id="mmX" aria-label="Close">×</button></div>
      <dl class="facts wide"><dt>Where</dt><dd>${esc(m.storage_id || "—")} ${esc(m.path)}</dd><dt>Licence</dt><dd>${esc(m.licence) || "not recorded"}</dd><dt>Provenance</dt><dd>${esc(m.provenance) || "—"}</dd><dt>Runtimes</dt><dd>${esc(m.runtimes.join(", ")) || "not recorded"}</dd></dl>
      <div class="acts"><button class="btn quiet" id="mmInt" type="button">Record Checksum and Size</button><button class="btn quiet" id="mmLic" type="button">Set Licence</button></div>
      <h3>Move</h3><div class="acts">${["verified", "approved", "quarantined", "retired", "discovered"].filter(s => s !== m.state && s !== "available").map(s => `<button class="btn quiet" data-st="${s}" type="button">${esc(s[0].toUpperCase() + s.slice(1))}</button>`).join("")}</div>
      <p class="muted small">Verified needs a recorded checksum. Approved needs a licence. Available is set by a device that reports the model loaded.</p><div class="acts"><button class="btn quiet" id="mmClose" type="button">Close</button></div>`, { label: m.name });
    $("#mmX", card).onclick = $("#mmClose", card).onclick = () => { closeDialog(); load(); };
    const run = async (fn, ok) => { try { await fn(); toast(ok); closeDialog(); await load(); } catch (err) { toast(err.message); } };
    $("#mmInt", card).onclick = async () => { closeDialog(); const v = await ask("Record Integrity", [{ name: "sha256", label: "SHA-256 checksum", required: true, hint: "64 hexadecimal characters, from your own measurement." }, { name: "size_bytes", label: "Size in bytes", type: "number", required: true }]); if (v) run(() => api(`/registry/models/${m.id}/integrity`, { method: "POST", body: v }), "Recorded."); else load(); };
    $("#mmLic", card).onclick = async () => { closeDialog(); const v = await ask("Licence", [{ name: "licence", label: "Licence", required: true, value: m.licence }]); if (v) run(() => api(`/registry/models/${m.id}`, { method: "PATCH", body: v }), "Saved."); else load(); };
    $$("[data-st]", card).forEach(b => b.onclick = async () => { const to = b.dataset.st; let reason = ""; if (to === "quarantined" || to === "retired") { closeDialog(); const v = await ask(`Why ${to}?`, [{ name: "reason", label: "Reason", required: true }]); if (!v) { load(); return; } reason = v.reason; } run(() => api(`/registry/models/${m.id}/state`, { method: "POST", body: { to, reason } }), "Moved."); });
  }

  $("#eStop", host).onclick = async () => {
    if (data?.jobs.stopped) {
      const held = data.jobs.counts.queued + data.jobs.counts.awaiting_approval;
      let choice = "release";
      if (held) {
        const v = await ask("Resume After the Emergency Stop", [{ name: "held", label: `What should happen to the ${held} job${held === 1 ? "" : "s"} that ${held === 1 ? "was" : "were"} held?`, type: "select", required: true, options: [["release", "Release them: they run again"], ["cancel", "Cancel them"]], hint: "Work that already ended stays ended. Nothing that already happened outside Echo is undone." }], { ok: "Resume" });
        if (!v) return;
        choice = v.held;
      } else if (!await confirmDialog("Resume?", "Employees and devices can take work again.", "Resume")) return;
      act(() => api("/controls/emergency-stop", { method: "POST", body: { clear: true, held: choice } }), r => `Resumed. ${r.held_cancelled} held jobs cancelled, ${r.held_released} released.`);
      return;
    }
    if (await confirmDialog("Use the emergency stop?", "Running work is cancelled and speech is cut off. Work that may already have changed something outside Echo is marked Uncertain and listed. Queued work is held, not deleted. Devices stop taking work. Nothing that already happened is undone. It stays on, even after a restart, until you resume. Sign-in and this screen keep working.", "Stop Everything"))
      act(() => api("/controls/emergency-stop", { method: "POST", body: {} }), r => `Stopped. ${r.cancelled} running jobs cancelled, ${r.uncertain.length} uncertain${r.uncertain.length ? ` (${r.uncertain.join(", ")})` : ""}, ${r.held} held.`);
  };
  $$("[data-tab]", host).forEach(b => b.onclick = () => { tab = b.dataset.tab; store.set("adminTab", tab); $$("[data-tab]", host).forEach(x => x.setAttribute("aria-pressed", String(x === b))); load(); });
  await load();
  const tick = () => { timer = setTimeout(async () => { if (!/TEXTAREA|SELECT|INPUT/.test(document.activeElement?.tagName || "") && $("#scrim").hidden && tab !== "knowledge") await load(); if (!dead) tick(); }, 10000); };
  tick();
  return { destroy() { dead = true; clearTimeout(timer); } };
}
