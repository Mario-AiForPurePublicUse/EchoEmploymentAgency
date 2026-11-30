import { api } from "./api.js";
import { forgetThisSession } from "./session.js";
import { S, can, fullName, loadPeople, person } from "./state.js";
import { $, $$, APPEARANCES, ago, appearance, dateTime, esc, newKey, setAppearance, skeleton, toast } from "./util.js";
import { closeDialog, confirmDialog, openDialog } from "./dialog.js";

/* The ID people see: TSK-0006 for task 6, APR-0001 for approval 1. */
const subjectKey = (type, id) => type === "task" ? `TSK-${String(id).padStart(4, "0")}` : type === "approval" ? `APR-${String(id).padStart(4, "0")}` : id;

const row = (label, value) => `<dt>${esc(label)}</dt><dd>${value}</dd>`;

export async function mount(host) {
  const manager = person(S.manager);
  host.innerHTML = `<section class="settings"><div class="th"><h1>Settings</h1></div>
    <nav class="toc" aria-label="On this page"><a href="#s-account">Account</a><a href="#s-sessions">Sessions</a><a href="#s-permissions">Permissions</a><a href="#s-intelligence">Intelligence</a><a href="#s-preferences">Preferences</a><a href="#s-notifications">Notifications</a><a href="#s-logs">Logs</a></nav>
    <div id="settingsBody">${skeleton()}</div></section>`;
  host.querySelector(".toc").onclick = e => {
    const a = e.target.closest("a");
    if (!a) return;
    e.preventDefault();
    host.querySelector(a.getAttribute("href"))?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  };

  let sessions = [], models = [], nprefs = { muted_kinds: [], min_urgency: "low", quiet_start: "", quiet_end: "" };
  const logs = { tab: "activity", items: [], decisions: [], done: false };

  async function load() {
    [sessions, models, nprefs] = await Promise.all([api("/sessions").then(r => r.items), api("/models").then(r => r.items), api("/notifications/prefs")]);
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
      <h3>${esc(u.role_label)} account can</h3><ul class="plain">${u.can.map(c => `<li>${esc(S.vocab.capabilities[c] || c)}</li>`).join("")}</ul>
      <h3>${esc(fullName(S.manager))} must ask you first before it will</h3>
      <ul class="plain">${Object.values(S.vocab.sensitive_actions).map(a => `<li>${esc(a)}</li>`).join("")}</ul></section>

    <section class="ucard" id="s-intelligence"><h2>Intelligence</h2>
      <p class="sub">The list of models the agents can run on. ${esc(fullName(S.manager))} runs on <code>${esc(manager?.model_id || "no model yet")}</code>. Choose each agent's model on the <a href="#usage">Usage</a> screen. Only Claude models can be chosen for now.</p>
      <h3>Models</h3><p class="sub">Use the exact identifier the provider gives, such as <code>claude-opus-5-5</code> or <code>gemma3:27b</code>.</p>
      <ul class="mlist">${models.map(m => `<li><div><b>${esc(m.label)}</b><code class="mid">${esc(m.id)}</code>${m.provider ? `<span class="muted small">${esc(m.provider)}</span>` : ""}</div>
          <span class="small muted">${m.agents ? "In use" : "Not in use"}</span>
          ${brain ? `<button class="btn quiet" type="button" data-rmmodel="${esc(m.id)}" ${m.agents ? "disabled" : ""} aria-label="Remove ${esc(m.label)}" title="${m.agents ? "In use, so it cannot be removed" : "Remove from the list"}">Remove</button>` : ""}</li>`).join("")}</ul>
      ${brain ? `<form class="addm" id="mForm"><label>Model Identifier<input id="mId" maxlength="120" required placeholder="claude-opus-5-5"></label>
        <label>Name<input id="mLabel" maxlength="80" placeholder="Optional"></label><label>Provider<input id="mProv" maxlength="60" placeholder="Optional"></label>
        <button class="btn quiet" type="submit">Add Model</button></form>` : ""}</section>

    <section class="ucard" id="s-preferences"><h2>Preferences</h2>
      <label class="field">Appearance<select id="pTheme">${APPEARANCES.map(([k, v]) => `<option value="${k}" ${k === appearance() ? "selected" : ""}>${v}${k === "system" ? " (follows your computer)" : ""}</option>`).join("")}</select></label>
      <p class="sub">Light or dark, or follow your computer. It is also on the button next to Sign Out in the menu.</p>
      <label class="field">Stay signed in for<select id="pDays">${[[1, "1 day"], [7, "7 days"], [30, "30 days"]].map(([v, l]) => `<option value="${v}" ${v === u.preferences.session_days ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <p class="sub">Applies the next time you sign in.</p>
      <label class="field">When writing a message<select id="pEnter"><option value="1" ${u.preferences.enter_sends ? "selected" : ""}>Enter sends, Shift+Enter starts a new line</option>
        <option value="0" ${u.preferences.enter_sends ? "" : "selected"}>Command or Control+Enter sends, Enter starts a new line</option></select></label>
      <p class="sub">Light and dark appearance follow your computer's setting.</p></section>

    <section class="ucard" id="s-notifications"><h2>Notifications</h2><p class="sub">What reaches the bell. Each event is delivered once. A product can have its own settings on its Settings tab.</p>
      <label class="field">Lowest urgency to show<select id="nUrg">${["low", "normal", "high"].map(x => `<option ${x === nprefs.min_urgency ? "selected" : ""}>${x}</option>`).join("")}</select></label>
      <div class="two"><label class="field">Quiet hours start (UTC)<input id="nQs" value="${esc(nprefs.quiet_start)}" placeholder="22:00" maxlength="5"></label><label class="field">Quiet hours end (UTC)<input id="nQe" value="${esc(nprefs.quiet_end)}" placeholder="07:00" maxlength="5"></label></div>
      <p class="sub">During quiet hours routine notifications are kept but not counted. Urgent ones still come through.</p>
      <div class="field"><label>Turn off these kinds</label><span class="checks" id="nKinds">${Object.entries(S.vocab.notification_kinds || {}).map(([k, l]) => `<label class="chk"><input type="checkbox" value="${esc(k)}" ${nprefs.muted_kinds.includes(k) ? "checked" : ""}> ${esc(l)}</label>`).join("")}</span></div>
      <div class="acts"><button class="btn quiet" id="nSave" type="button">Save Notification Settings</button></div></section>

    <section class="ucard" id="s-logs"><h2>Logs</h2><p class="sub">Written by the program and never changed or removed.</p>
      <div class="seg" role="group" aria-label="Which log"><button type="button" data-log="activity" aria-pressed="${logs.tab === "activity"}">Activity</button><button type="button" data-log="decisions" aria-pressed="${logs.tab === "decisions"}">Decisions</button></div>
      <ul class="feed logs">${(logs.tab === "activity" ? logs.items.map(a => `<li><span class="what">${esc(a.text)}</span><span class="when">${esc(dateTime(a.at))}</span></li>`)
        : logs.decisions.map(d => `<li><span class="what"><b>${esc(fullName(d.decided_by))}</b> ${esc(d.decision)} ${esc(d.subject_type)} ${esc(subjectKey(d.subject_type, d.subject_id))}${d.note ? `: ${esc(d.note)}` : ""}</span><span class="when">${esc(dateTime(d.at))}</span></li>`)).join("") || `<li class="empty">Nothing yet.</li>`}</ul>
      ${logs.tab === "activity" && !logs.done ? `<div class="acts"><button class="btn quiet" type="button" id="moreLog">Show More</button></div>` : ""}</section>`;
    bind();
  }

  function bind() {
    $("#pwBtn", host).onclick = changePassword;
    $("#soBtn", host).onclick = async () => { try { await api("/logout", { method: "POST" }); } catch (_) { /* the page reloads either way */ } await forgetThisSession(); location.reload(); };
    $$("[data-end]", host).forEach(b => b.onclick = async () => { try { await api(`/sessions/${b.dataset.end}`, { method: "DELETE" }); toast("Signed out."); await load(); } catch (err) { toast(err.message); } });
    const others = $("#endOthers", host);
    if (others) others.onclick = async () => { try { const r = await api("/sessions/end-others", { method: "POST" }); toast(`Signed out ${r.ended} other ${r.ended === 1 ? "session" : "sessions"}.`); await load(); } catch (err) { toast(err.message); } };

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
    $("#nSave", host).onclick = async () => {
      try {
        await api("/notifications/prefs", { method: "PUT", body: { product_id: null, min_urgency: $("#nUrg", host).value, quiet_start: $("#nQs", host).value.trim(), quiet_end: $("#nQe", host).value.trim(), muted_kinds: $$("#nKinds input:checked", host).map(i => i.value) } });
        toast("Saved.");
      } catch (err) { toast(err.message); }
    };
    $("#pTheme", host).onchange = e => setAppearance(e.target.value);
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
