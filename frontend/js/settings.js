import { api } from "./api.js";
import { S, can, fullName, loadPeople, person } from "./state.js";
import { $, $$, ago, dateTime, esc, newKey, skeleton, toast } from "./util.js";
import { closeDialog, confirmDialog, openDialog } from "./dialog.js";

const CAPABILITIES = {
  approvals: "Approve or decline requests from Claude Krish.",
  organization: "Edit profiles and pictures.",
  intelligence: "Choose which model Claude Krish runs on, and the list of models.",
  memory: "Add to and forget what Claude Krish keeps in memory.",
  account: "Manage this account, its password and its sessions.",
};

const IMPLEMENTED = [
  "Sign in and out with your own password, with sessions you can see and end, and a password you can change.",
  "Home, with what needs you and what just happened.",
  "A private Board Room that keeps every message.",
  "Tasks with unique IDs, a review step before completion, sub tasks and a full history.",
  "The organization chart and profiles, with pictures you can change.",
  "A memory for Claude Krish that you can add to and clear.",
  "Approval requests that can be decided once, and an approval that can be carried out once.",
  "An activity log and a decision log that can only be added to.",
  "Requests that run once even when they are sent twice.",
  "Choosing which model Claude Krish runs on.",
  "Running on macOS and Windows, and listening on the Tailscale network only.",
];
const PLACEHOLDERS = [
  "Claude Krish's intelligence. No model is connected, so nothing replies in the Board Room yet.",
  "Memories added automatically from conversations. For now you add them yourself.",
  "Approval requests sent by Claude Krish. The approving works; the first request here is sample content.",
  "Adding team members on screen. The chart is ready for them.",
  "Infrastructure settings.",
  "The sample tasks, messages and activity you see until you start with ECHO_SAMPLE=0.",
];

/* The ID people see: TSK-0006 for task 6, APR-0001 for approval 1. */
const subjectKey = (type, id) => type === "task" ? `TSK-${String(id).padStart(4, "0")}` : type === "approval" ? `APR-${String(id).padStart(4, "0")}` : id;

const row = (label, value) => `<dt>${esc(label)}</dt><dd>${value}</dd>`;

export async function mount(host) {
  const manager = person(S.manager);
  host.innerHTML = `<section class="settings"><div class="th"><h1>Settings</h1></div>
    <nav class="toc" aria-label="On this page"><a href="#s-account">Account</a><a href="#s-sessions">Sessions</a><a href="#s-permissions">Permissions</a><a href="#s-intelligence">Intelligence</a><a href="#s-preferences">Preferences</a><a href="#s-logs">Logs</a><a href="#s-about">About</a></nav>
    <div id="settingsBody">${skeleton()}</div></section>`;
  host.querySelector(".toc").onclick = e => {
    const a = e.target.closest("a");
    if (!a) return;
    e.preventDefault();
    host.querySelector(a.getAttribute("href"))?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  };

  let sessions = [], models = [], changelog = { entries: [] };
  const logs = { tab: "activity", items: [], decisions: [], done: false };

  async function load() {
    [sessions, models, changelog] = await Promise.all([api("/sessions").then(r => r.items), api("/models").then(r => r.items), api("/changelog").catch(() => ({ entries: [] }))]);
    const [a, d] = await Promise.all([api("/activity?limit=20"), api("/decisions?limit=20")]);
    logs.items = a.items; logs.decisions = d.items; logs.done = a.items.length < 20;
    draw();
  }

  function draw() {
    const u = S.user, rank = person(S.me)?.rank, brain = can("intelligence");
    $("#settingsBody", host).innerHTML = `
    <section class="ucard" id="s-account"><h2>Account</h2>
      <dl class="facts">${row("Name", esc(u.name))}${row("Sign-in name", esc(u.login))}${row("Account role", `${esc(u.role_label)} <span class="muted small">decides what this account may do</span>`)}
        ${row("Organizational rank", `${esc(rank)} <span class="muted small">only describes where you sit; it does not change what the account may do</span>`)}</dl>
      <div class="acts"><button class="btn quiet" type="button" id="pwBtn">Change Password</button><button class="btn quiet" type="button" id="soBtn">Sign Out</button></div></section>

    <section class="ucard" id="s-sessions"><h2>Sessions</h2><p class="sub">Every browser that is signed in as you. End any you do not recognize.</p>
      <ul class="sess">${sessions.map(s => `<li><div><b>${esc(s.agent || "A browser")}</b>${s.current ? ` <span class="pill ps-active">This browser</span>` : ""}
          <span class="muted small">${esc(s.address)} · started ${esc(dateTime(s.created_at))} · last active ${esc(ago(s.last_seen))}</span></div>
          ${s.current ? "" : `<button class="btn quiet" type="button" data-end="${esc(s.id)}">Sign Out</button>`}</li>`).join("")}</ul>
      ${sessions.length > 1 ? `<div class="acts"><button class="btn quiet" type="button" id="endOthers">Sign Out All Other Sessions</button></div>` : ""}</section>

    <section class="ucard" id="s-permissions"><h2>Permissions</h2>
      <p class="sub">An account has a role. A person also has a rank in the organization. They are separate.</p>
      <h3>${esc(u.role_label)} account can</h3><ul class="plain">${u.can.map(c => `<li>${esc(CAPABILITIES[c] || c)}</li>`).join("")}</ul>
      <h3>${esc(fullName(S.manager))} must ask you first before it will</h3>
      <ul class="plain">${Object.values(S.vocab.sensitive_actions).map(a => `<li>${esc(a)}</li>`).join("")}</ul></section>

    <section class="ucard" id="s-intelligence"><h2>Intelligence</h2>
      <p class="sub">The model behind ${esc(fullName(S.manager))}. No model is connected yet, so this chooses which one will be used.</p>
      <label class="field">Model for ${esc(fullName(S.manager))}<select id="mModel" ${brain ? "" : "disabled"}>${models.map(m => `<option value="${esc(m.id)}" ${m.id === manager?.model_id ? "selected" : ""}>${esc(m.label)} · ${esc(m.id)}</option>`).join("")}</select></label>
      ${brain ? `<div class="acts"><button class="btn" type="button" id="mSave" disabled>Save Model</button></div>` : ""}
      <h3>Models</h3><p class="sub">Use the exact identifier the provider gives, such as <code>claude-opus-5-5</code> or <code>gemma3:27b</code>.</p>
      <ul class="mlist">${models.map(m => `<li><div><b>${esc(m.label)}</b><code class="mid">${esc(m.id)}</code>${m.provider ? `<span class="muted small">${esc(m.provider)}</span>` : ""}</div>
          <span class="small muted">${m.agents ? "In use" : "Not in use"}</span>
          ${brain ? `<button class="btn quiet" type="button" data-rmmodel="${esc(m.id)}" ${m.agents ? "disabled" : ""} aria-label="Remove ${esc(m.label)}" title="${m.agents ? "In use, so it cannot be removed" : "Remove from the list"}">Remove</button>` : ""}</li>`).join("")}</ul>
      ${brain ? `<form class="addm" id="mForm"><label>Model Identifier<input id="mId" maxlength="120" required placeholder="claude-opus-5-5"></label>
        <label>Name<input id="mLabel" maxlength="80" placeholder="Optional"></label><label>Provider<input id="mProv" maxlength="60" placeholder="Optional"></label>
        <button class="btn quiet" type="submit">Add Model</button></form>` : ""}</section>

    <section class="ucard" id="s-preferences"><h2>Preferences</h2>
      <label class="field">Stay signed in for<select id="pDays">${[[1, "1 day"], [7, "7 days"], [30, "30 days"]].map(([v, l]) => `<option value="${v}" ${v === u.preferences.session_days ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <p class="sub">Applies the next time you sign in.</p>
      <label class="field">When writing a message<select id="pEnter"><option value="1" ${u.preferences.enter_sends ? "selected" : ""}>Enter sends, Shift+Enter starts a new line</option>
        <option value="0" ${u.preferences.enter_sends ? "" : "selected"}>Command or Control+Enter sends, Enter starts a new line</option></select></label>
      <p class="sub">Light and dark appearance follow your computer's setting.</p></section>

    <section class="ucard" id="s-logs"><h2>Logs</h2><p class="sub">Written by the program and never changed or removed.</p>
      <div class="seg" role="group" aria-label="Which log"><button type="button" data-log="activity" aria-pressed="${logs.tab === "activity"}">Activity</button><button type="button" data-log="decisions" aria-pressed="${logs.tab === "decisions"}">Decisions</button></div>
      <ul class="feed logs">${(logs.tab === "activity" ? logs.items.map(a => `<li><span class="what">${esc(a.text)}</span><span class="when">${esc(dateTime(a.at))}</span></li>`)
        : logs.decisions.map(d => `<li><span class="what"><b>${esc(fullName(d.decided_by))}</b> ${esc(d.decision)} ${esc(d.subject_type)} ${esc(subjectKey(d.subject_type, d.subject_id))}${d.note ? `: ${esc(d.note)}` : ""}</span><span class="when">${esc(dateTime(d.at))}</span></li>`)).join("") || `<li class="empty">Nothing yet.</li>`}</ul>
      ${logs.tab === "activity" && !logs.done ? `<div class="acts"><button class="btn quiet" type="button" id="moreLog">Show More</button></div>` : ""}</section>

    <section class="ucard" id="s-about"><h2>About</h2>
      <p>Echo Employment Agency <span class="pill">v${esc(changelog.version || "")}</span></p>
      <h3>What Works Now</h3><ul class="plain">${IMPLEMENTED.map(i => `<li>${esc(i)}</li>`).join("")}</ul>
      <h3>Not Built or Not Connected Yet</h3><ul class="plain placeholder">${PLACEHOLDERS.map(i => `<li>${esc(i)}</li>`).join("")}</ul>
      <h3>Update Log</h3><p class="muted small">Every change gets a version. <b>Major</b> (3.0.0): a major improvement. <b>Minor</b> (2.1.0): a feature or a small improvement. <b>Patch</b> (2.0.1): a fix. The newest is first.</p>
      ${changelog.entries.map(e => `<article class="rel"><h3><span class="ver">v${esc(e.version)}</span> ${esc(e.title)} <span class="muted small">${esc(new Date(e.date + "T12:00:00").toLocaleDateString([], { month: "long", day: "numeric", year: "numeric" }))}</span></h3>
        <ul>${e.items.map(i => `<li>${esc(i)}</li>`).join("")}</ul></article>`).join("")}</section>`;
    bind();
  }

  function bind() {
    $("#pwBtn", host).onclick = changePassword;
    $("#soBtn", host).onclick = async () => { try { await api("/logout", { method: "POST" }); } catch (_) { /* the page reloads either way */ } location.reload(); };
    $$("[data-end]", host).forEach(b => b.onclick = async () => { try { await api(`/sessions/${b.dataset.end}`, { method: "DELETE" }); toast("Signed out."); await load(); } catch (err) { toast(err.message); } });
    const others = $("#endOthers", host);
    if (others) others.onclick = async () => { try { const r = await api("/sessions/end-others", { method: "POST" }); toast(`Signed out ${r.ended} other ${r.ended === 1 ? "session" : "sessions"}.`); await load(); } catch (err) { toast(err.message); } };

    const select = $("#mModel", host), save = $("#mSave", host);
    if (save) {
      select.onchange = () => { save.disabled = select.value === person(S.manager)?.model_id; };
      save.onclick = async () => {
        try { await api("/agents/models", { method: "PUT", body: { assignments: { [S.manager]: select.value } } }); toast("Model saved."); await loadPeople(); await load(); }
        catch (err) { toast(err.message); }
      };
    }
    $$("[data-rmmodel]", host).forEach(b => b.onclick = async () => {
      try { await api(`/models/${encodeURIComponent(b.dataset.rmmodel).replace(/%2F/g, "/")}`, { method: "DELETE" }); toast("Removed from the list."); await load(); } catch (err) { toast(err.message); }
    });
    const add = $("#mForm", host);
    if (add) add.onsubmit = async e => {
      e.preventDefault();
      try { await api("/models", { method: "POST", body: { id: $("#mId", host).value, label: $("#mLabel", host).value, provider: $("#mProv", host).value } }); toast("Added to the list."); await load(); }
      catch (err) { toast(err.message); }
    };

    const prefs = async body => { try { const r = await api("/preferences", { method: "PUT", body }); S.user = r.user; toast("Saved."); } catch (err) { toast(err.message); } };
    $("#pDays", host).onchange = e => prefs({ session_days: Number(e.target.value) });
    $("#pEnter", host).onchange = e => prefs({ enter_sends: e.target.value === "1" });

    $$("[data-log]", host).forEach(b => b.onclick = () => { logs.tab = b.dataset.log; draw(); });
    const more = $("#moreLog", host);
    if (more) more.onclick = async () => {
      try { const r = await api(`/activity?limit=20&before=${logs.items.at(-1).id}`); logs.items.push(...r.items); logs.done = r.items.length < 20; draw(); } catch (err) { toast(err.message); }
    };
  }

  function changePassword() {
    const card = openDialog(`<form id="pwForm"><div class="top"><div><h2>Change Password</h2><div class="sub">Every other session will be signed out.</div></div>
        <button class="x" type="button" id="pwX" aria-label="Close">×</button></div>
      <label class="field">Current Password<input id="pwOld" type="password" autocomplete="current-password" required></label>
      <label class="field">New Password<input id="pwNew" type="password" autocomplete="new-password" required minlength="10"></label>
      <label class="field">New Password Again<input id="pwAgain" type="password" autocomplete="new-password" required></label>
      <p class="hint">Use at least 10 characters.</p><p class="formerr" id="pwErr" role="alert" hidden></p>
      <div class="acts"><button class="btn" type="submit">Change Password</button><button class="btn quiet" type="button" id="pwNo">Cancel</button></div></form>`, { label: "Change Password" });
    $("#pwX", card).onclick = $("#pwNo", card).onclick = closeDialog;
    $("#pwForm", card).onsubmit = async e => {
      e.preventDefault();
      const err = $("#pwErr", card);
      err.hidden = true;
      if ($("#pwNew", card).value !== $("#pwAgain", card).value) { err.textContent = "The two new passwords are not the same."; err.hidden = false; return; }
      try {
        await api("/password", { method: "POST", body: { current: $("#pwOld", card).value, new: $("#pwNew", card).value } });
        closeDialog();
        toast("Password changed. Your other sessions were signed out.");
        await load();
      } catch (e2) { err.textContent = e2.message; err.hidden = false; }
    };
  }

  try { await load(); } catch (err) { $("#settingsBody", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  return { destroy() {} };
}
