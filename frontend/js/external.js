import { api } from "./api.js";
import { S, avatar, can } from "./state.js";
import { $, $$, ago, esc, toast } from "./util.js";
import { closeDialog, confirmDialog, openDialog } from "./dialog.js";

const STATE = { unlinked: ["Not Linked", "offline"], revoked: ["Revoked", "blocked"], suspended: ["Suspended", "away"], online: ["Online", "active"], idle: ["Idle", "away"], offline: ["Offline", "offline"] };

/* External Agents: assistants linked from outside Echo, such as AiNanban. They are not part of the chart and are not Echo's own agents. */
export async function externalHtml() {
  const { items } = await api("/assistants");
  const admin = can("assistants");
  return `<h2 class="extH">External Agents</h2>
    <p class="muted small extNote">Assistants linked from outside Echo. They reach Echo only through the support channel, with their own sign-in, and only see their own tickets.</p>
    <div class="extlist">${items.map(a => {
      const [label, tone] = STATE[a.connection] || [a.connection, "offline"];
      return `<article class="extcard" data-id="${esc(a.id)}">
        <div class="exthead">${avatar(a.person.id, "lg")}<div class="who"><b>${esc(a.person.name)}</b><span class="muted small">${esc(a.person.job_title)}</span>
          <div class="chips"><span class="pill">External Agent</span><span class="pill ps-${tone}">${esc(label)}</span></div></div></div>
        <dl class="facts">
          <dt>Identifier</dt><dd><code>${esc(a.id)}</code></dd><dt>Owner</dt><dd>${esc(S.byId.get(a.owner)?.name || a.owner)}</dd>
          <dt>Account</dt><dd>${a.account_ref ? `<code>${esc(a.account_ref)}</code>` : `<span class="muted">Not linked yet</span>`}</dd>
          <dt>Device</dt><dd>${a.device ? `${esc(a.device)}${a.app_version ? ` · app ${esc(a.app_version)}` : ""}` : `<span class="muted">—</span>`}</dd>
          <dt>Last Heard</dt><dd>${a.last_seen_at ? esc(ago(a.last_seen_at)) : `<span class="muted">Never</span>`}</dd>
          <dt>Open Tickets</dt><dd>${a.open_tickets}</dd></dl>
        <h3>What It May Do</h3><ul class="plain scopes">${a.scopes.map(s => `<li>${esc(S.vocab.assistant_scopes[s] || s)}</li>`).join("") || `<li class="muted">Nothing.</li>`}</ul>
        <div class="acts"><button class="btn quiet" type="button" data-profile="${esc(a.person.id)}">Open Profile</button>
          ${admin ? `<button class="btn" type="button" data-link="${esc(a.id)}">${a.status === "linked" ? "Link Again" : "Link"}</button>
          <button class="btn quiet" type="button" data-scopes="${esc(a.id)}">Permissions</button>
          ${a.status === "linked" ? `<button class="btn quiet danger" type="button" data-revoke="${esc(a.id)}">Revoke Access</button>` : ""}` : ""}</div></article>`;
    }).join("")}</div>`;
}

export function bindExternal(root, reload) {
  const find = id => api("/assistants").then(r => r.items.find(a => a.id === id));
  $$("[data-link]", root).forEach(b => b.onclick = async () => {
    try {
      const made = await api(`/assistants/${encodeURIComponent(b.dataset.link)}/link-code`, { method: "POST", body: {} });
      const card = openDialog(`<div class="top"><div><h2>Link ${esc(b.dataset.link === "ainanban" ? "AiNanban" : b.dataset.link)}</h2><div class="sub">Enter these in the assistant. The code works once and expires at ${esc(new Date(made.expires_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }))}.</div></div>
          <button class="x" type="button" id="lkX" aria-label="Close">×</button></div>
        <label class="field">One-Time Code<div class="codebox" id="lkCode">${esc(made.code)}</div></label>
        <label class="field">Server Address<div class="codebox small" id="lkUrl">${esc(made.server_url)}</div></label>
        <p class="hint">It is shown only now and is never stored. Use the address you reach Echo on over Tailscale. Reaching the server is not enough: the assistant must register with this code, and every call after that carries its own token.</p>
        <div class="acts"><button class="btn quiet" type="button" id="lkCopy">Copy Code</button><button class="btn" type="button" id="lkDone">Done</button></div>`, { label: "Link an assistant" });
      $("#lkX", card).onclick = $("#lkDone", card).onclick = () => { closeDialog(); reload(); };
      $("#lkCopy", card).onclick = async () => { try { await navigator.clipboard.writeText(made.code); toast("Copied."); } catch (_) { toast("Select the code and copy it by hand."); } };
    } catch (err) { toast(err.message); }
  });
  $$("[data-revoke]", root).forEach(b => b.onclick = async () => {
    if (!(await confirmDialog("Revoke access?", "Every credential stops working at once. It can only connect again with a new link code.", "Revoke"))) return;
    try { await api(`/assistants/${encodeURIComponent(b.dataset.revoke)}/revoke`, { method: "POST" }); toast("Access revoked."); reload(); } catch (err) { toast(err.message); }
  });
  $$("[data-scopes]", root).forEach(b => b.onclick = async () => {
    const a = await find(b.dataset.scopes);
    const card = openDialog(`<form id="spForm"><div class="top"><div><h2>Permissions</h2><div class="sub">What ${esc(a.person.name)} may do. A change applies on its very next call.</div></div><button class="x" type="button" id="spX" aria-label="Close">×</button></div>
      <fieldset class="picks">${Object.entries(S.vocab.assistant_scopes).map(([k, v]) => `<label class="pickrow"><span class="who"><b>${esc(v)}</b><small><code>${esc(k)}</code></small></span><input type="checkbox" name="s" value="${esc(k)}" ${a.scopes.includes(k) ? "checked" : ""}></label>`).join("")}</fieldset>
      <div class="acts"><button class="btn" type="submit">Save</button><button class="btn quiet" type="button" id="spNo">Cancel</button></div></form>`, { label: "Permissions" });
    $("#spX", card).onclick = $("#spNo", card).onclick = closeDialog;
    $("#spForm", card).onsubmit = async e => {
      e.preventDefault();
      try { await api(`/assistants/${encodeURIComponent(a.id)}/scopes`, { method: "PUT", body: { scopes: $$("[name=s]:checked", card).map(c => c.value) } }); closeDialog(); toast("Permissions saved."); reload(); } catch (err) { toast(err.message); }
    };
  });
}
