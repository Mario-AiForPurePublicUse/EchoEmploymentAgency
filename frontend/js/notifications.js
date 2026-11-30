import { api } from "./api.js";
import { $, $$, ago, esc, toast } from "./util.js";
import { closeDrawer, openDrawer } from "./drawer.js";

const LINK = { approval: "#home", ticket: "#support", bug: "#support", feature_request: "#support", message: "#chat", meeting: "#chat", task_assigned: "#tasks", task_done: "#tasks", task_blocked: "#tasks", deadline: "#tasks", infrastructure: "#admin", product_status: "#home" };

/* The bell: what needs attention, one line each, newest first. Opening one marks it read. Nothing here repeats: the server delivers each event once per person. */
export async function openNotifications(refresh = () => {}) {
  let list;
  try { list = await api("/notifications"); } catch (err) { toast(err.message); return; }
  const drawer = openDrawer(`<div class="dhead"><h2>Notifications</h2><button class="x" type="button" id="nX" aria-label="Close">×</button></div><div class="dbody">
    ${list.items.length ? `<ul class="nlist">${list.items.map(n => `<li class="${n.unread && !n.held ? "unread" : ""}"><a href="${esc(n.product_id && (n.kind === "ticket" || n.kind === "bug" || n.kind === "feature_request") ? `#product/${n.product_id}` : LINK[n.kind] || "#home")}" data-n="${n.id}"><b>${esc(n.title)}</b>${n.body ? `<span>${esc(n.body)}</span>` : ""}<small>${esc(n.kind_label)} · ${esc(ago(n.created_at))}${n.held ? " · held for quiet hours" : ""}</small></a></li>`).join("")}</ul>` : `<p class="empty">Nothing needs your attention.</p>`}
    ${list.unread ? `<div class="acts"><button class="btn quiet" id="nAll" type="button">Mark All Read</button></div>` : ""}</div>`, { label: "Notifications" });
  $("#nX", drawer).onclick = closeDrawer;
  const mark = async ids => { try { await api("/notifications/read", { method: "POST", body: ids ? { ids } : {} }); refresh(); } catch (_) { /* the next refresh shows the truth */ } };
  $$("[data-n]", drawer).forEach(a => a.addEventListener("click", () => { mark([Number(a.dataset.n)]); closeDrawer(); }));
  const all = $("#nAll", drawer); if (all) all.onclick = async () => { await mark(); closeDrawer(); };
}
