import { api } from "./api.js";
import { forgetThisSession } from "./session.js";
import { S, avatar, can, person } from "./state.js";
import { $, $$, APPEARANCES, appearance, esc, setAppearance, skeleton, store, toast } from "./util.js";
import { openProfile } from "./profile.js";
import { attentionCount } from "./attention.js";
import * as home from "./home.js";
import * as board from "./board.js";
import * as tasks from "./tasks.js";
import * as org from "./org.js";
import * as settings from "./settings.js";
import * as chat from "./chat.js";
import * as support from "./support.js";
import * as usage from "./usage.js";
import * as help from "./help.js";
import * as updates from "./updates.js";
import * as product from "./product.js";
import * as admin from "./admin.js";
import { openNotifications } from "./notifications.js";

const VIEWS = { home, board, chat, tasks, support, org, usage, settings, help, updates, product, admin };
const ICON = p => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
const NAV = [
  ["home", "Home", ICON(`<path d="M4 11l8-7 8 7M6 10v9h12v-9"/>`)],
  ["board", "The Board Room", ICON(`<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z"/>`)],
  ["chat", "Chat Rooms", ICON(`<path d="M4 4.5h10a2 2 0 0 1 2 2V11a2 2 0 0 1-2 2H9l-3.5 2.8V13H4a1 1 0 0 1-1-1V5.5a1 1 0 0 1 1-1z"/><path d="M19 8.5h.5a1.5 1.5 0 0 1 1.5 1.5v5.2a1.5 1.5 0 0 1-1.5 1.5H19v2.6l-3.4-2.6H10.5a1.5 1.5 0 0 1-1.5-1.5V15"/>`)],
  ["tasks", "Tasks", ICON(`<rect x="4" y="4" width="4" height="16" rx="1.5"/><rect x="10" y="4" width="4" height="10" rx="1.5"/><rect x="16" y="4" width="4" height="13" rx="1.5"/>`)],
  ["support", "Support", ICON(`<path d="M4 13a8 8 0 0 1 16 0"/><rect x="3" y="12" width="4" height="7" rx="1.6"/><rect x="17" y="12" width="4" height="7" rx="1.6"/><path d="M19 19c0 1.6-2 2.5-5 2.5"/>`)],
  ["org", "Organization", ICON(`<rect x="9" y="3" width="6" height="5" rx="1.5"/><rect x="3" y="16" width="6" height="5" rx="1.5"/><rect x="15" y="16" width="6" height="5" rx="1.5"/><path d="M12 8v4M6 16v-2h12v2"/>`)],
  ["usage", "Usage", ICON(`<path d="M5 20v-8M12 20V5M19 20v-5"/>`)],
  ["admin", "Administration", ICON(`<path d="M12 3l7 3v5c0 4.4-3 8.2-7 9.5C8 19.2 5 15.4 5 11V6z"/><path d="M9.5 12l1.8 1.8 3.4-3.6"/>`), "infrastructure"],
  ["settings", "Settings", ICON(`<circle cx="12" cy="12" r="3"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/>`)],
  ["help", "Help", ICON(`<circle cx="12" cy="12" r="9"/><path d="M9.6 9.4a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.2 1-1.2 1.8M12 17h.01"/>`)],
  ["updates", "Update Log", ICON(`<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>`)],
];
const TITLE = "Echo Employment Agency";

let current = null, token = 0, windowListeners = false;

/* The menu: the fixed screens, with each product's tab after Support, and Administration only for accounts that may use it. */
const PRODUCT_ICON = ICON(`<rect x="5" y="3" width="14" height="18" rx="3"/><path d="M10 18h4"/>`);
function navItems() {
  const items = NAV.filter(([, , , needs]) => !needs || can(needs));
  const at = items.findIndex(([id]) => id === "support") + 1;
  return [...items.slice(0, at), ...S.products.map(p => [`product/${p.id}`, p.name, PRODUCT_ICON]), ...items.slice(at)];
}

export function renderShell() {
  const me = person(S.me);
  $("#root").innerHTML = `<div class="app">
    <a class="skip" href="#" id="skip">Skip to the content</a><div class="offline" id="offline" role="status" hidden>Echo cannot be reached. What you see may be out of date, and nothing you do will be saved until it is back.</div>
    <nav class="rail" aria-label="Main">
      <div class="brand"><span class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 5h9M8 12h7M8 19h9M8 5v14"/></svg></span>
        <div>Echo Employment Agency<small>Your project, in order <a href="#settings" id="verTag" class="ver" title="What's new"></a></small></div></div>
      ${navItems().map(([id, label, icon]) => `<button class="nav" type="button" data-view="${esc(id)}" title="${esc(label)}">${icon}<span class="lbl">${esc(label)}</span>${id === "home" ? `<span class="badge" id="bNeeds" title="Needs your attention"></span>` : id === "support" ? `<span class="badge" id="bSupport" title="Unread tickets"></span>` : ""}</button>`).join("")}
      <div class="autopilot" id="autoWrap"><button class="switch" id="autoSw" type="button" role="switch" aria-checked="false" aria-labelledby="autoName" title="Autopilot"><i class="knob" aria-hidden="true"></i></button>
        <span class="alabel"><b id="autoName">Autopilot</b><small id="autoSub">Agents wait to be asked</small></span></div>
      <div class="railnote" id="railNote"></div>
      <div class="usercard">${avatar(S.me, "", true)}<span class="who"><b>${esc(me?.name || "You")}</b><small>${esc(S.user?.role_label || "")}</small></span>
        <button class="x so bell" id="bellBtn" type="button" aria-label="Notifications" title="Notifications"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20a2 2 0 0 0 4 0"/></svg><span class="badge" id="bBell"></span></button>
        <button class="x so" id="themeBtn" type="button"></button>
        <button class="x so" id="signOut" type="button" aria-label="Sign Out" title="Sign Out"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10"/></svg></button></div>
    </nav>
    <button class="railx" id="railX" type="button" aria-label="Collapse the menu" title="Collapse the menu"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg></button>
    <main id="view" tabindex="-1"></main></div>`;

  const app = $(".app");
  $("#skip").onclick = e => { e.preventDefault(); $("#view").focus(); };
  $("#bellBtn").onclick = () => openNotifications(() => window.dispatchEvent(new Event("echo:changed")));
  const showOffline = on => { const el = $("#offline"); if (el) el.hidden = !on; };
  if (!navigator.onLine) showOffline(true);
  if (!windowListeners) {                                   // the shell is drawn again whenever a person changes, so these are added once, not each time
    windowListeners = true;
    window.addEventListener("offline", () => showOffline(true));
    window.addEventListener("online", () => showOffline(false));
    window.addEventListener("echo:offline", () => showOffline(true));
    window.addEventListener("echo:online", () => showOffline(false));
    window.addEventListener("echo:products-changed", async () => { try { S.products = (await api("/products")).items; renderShell(); route(); } catch (_) { /* the next load shows it */ } });
  }
  $$(".rail [data-view]").forEach(b => b.onclick = () => { location.hash = "#" + b.dataset.view; });
  const setMini = on => {
    app.classList.toggle("mini", on);
    const x = $("#railX");
    x.setAttribute("aria-label", on ? "Expand the menu" : "Collapse the menu");
    x.title = x.getAttribute("aria-label");
    x.setAttribute("aria-expanded", String(!on));
    store.set("mini", on ? "1" : "0");
  };
  setMini(store.get("mini") === "1");
  $("#railX").onclick = () => setMini(!app.classList.contains("mini"));
  $("#signOut").onclick = async () => { try { await api("/logout", { method: "POST" }); } catch (_) { /* the page reloads either way */ } await forgetThisSession(); location.reload(); };
  api("/changelog").then(c => { if (c.version) $("#verTag").textContent = "v" + c.version; }).catch(() => {});
  $("#verTag").setAttribute("href", "#updates");
  drawAppearance();
  $("#themeBtn").onclick = () => {                                          // System, then Light, then Dark, then System again
    const order = APPEARANCES.map(([k]) => k);
    setAppearance(order[(order.indexOf(appearance()) + 1) % order.length]);
  };
  window.addEventListener("echo:appearance", drawAppearance);
  $("#autoSw").onclick = async () => {
    const sw = $("#autoSw"), next = sw.getAttribute("aria-checked") !== "true";
    drawAutopilot({ on: next, note: "" });                       // move the switch at once; put it back if the server refuses
    try { drawAutopilot(await api("/autopilot", { method: "PUT", body: { on: next } }), true); }
    catch (err) { drawAutopilot({ on: !next, note: "" }); toast(err.message); }
  };
}

/* The appearance button in the menu: a sun for Light, a moon for Dark, a half circle for System. */
const SHAPES = {
  light: `<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4"/>`,
  dark: `<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>`,
  system: `<circle cx="12" cy="12" r="8"/><path d="M12 4v16" /><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>`,
};
function drawAppearance() {
  const btn = $("#themeBtn");
  if (!btn) return;
  const now = appearance(), label = APPEARANCES.find(([k]) => k === now)[1];
  btn.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${SHAPES[now]}</svg>`;
  btn.setAttribute("aria-label", `Appearance: ${label}. Change it.`);
  btn.title = `Appearance: ${label}. Click for ${APPEARANCES[(APPEARANCES.findIndex(([k]) => k === now) + 1) % APPEARANCES.length][1]}.`;
}

/* The Autopilot switch in the menu. `say` adds a toast after a change. */
function drawAutopilot(a, say = false) {
  const sw = $("#autoSw");
  if (!sw) return;
  sw.setAttribute("aria-checked", String(a.on));
  sw.disabled = !can("autopilot");
  $("#autoWrap").classList.toggle("on", a.on);
  $("#autoSub").textContent = a.on ? (a.running ? "Agents are working on their own" : "On · no model connected yet") : "Agents wait to be asked";
  $("#autoWrap").title = a.on && a.note ? a.note : can("autopilot") ? "Let the agents work on their own. Approvals are still needed for sensitive actions." : "Only the administrator can change Autopilot.";
  if (say) toast(a.on ? `Autopilot is on. ${a.note || "The agents are working on their own."}` : "Autopilot is off. The agents wait to be asked.");
}

/* Show the screen named in the address bar. Anything else in the address bar is left alone. */
export async function route() {
  const [view, arg] = location.hash.slice(1).split("/");
  if (!VIEWS[view]) { if (!current) location.hash = "#home"; return; }
  if (view === "product" && !S.products.some(p => p.id === arg)) { location.hash = "#home"; return; }
  const navId = view === "product" ? `product/${arg}` : view;
  const mine = ++token;
  current?.destroy?.();
  current = null;
  $$(".rail [data-view]").forEach(b => b.setAttribute("aria-current", b.dataset.view === navId ? "page" : "false"));
  const host = $("#view");
  host.innerHTML = `<div class="pad">${skeleton()}</div>`;
  try {
    const screen = await VIEWS[view].mount(host, arg);
    if (mine !== token) { screen?.destroy?.(); return; }
    current = screen;
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches && host.animate) {
      host.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: "cubic-bezier(.2,.8,.2,1)" });
    }
  } catch (err) {
    if (mine === token) host.innerHTML = `<section class="tasks"><p class="empty">${esc(err.message)}</p></section>`;
  }
}

/* The number on Home, the tab title and the note under the menu: what needs Krish, and whether anything answers yet. */
export function startPulse() {
  const refresh = async () => {
    try {
      const h = await api("/home");
      const n = attentionCount(h.attention), badge = $("#bNeeds");
      if (badge) badge.textContent = n || "";
      drawAutopilot(h.autopilot);
      const bell = $("#bBell");
      if (bell) bell.textContent = h.notifications?.unread || "";
      const sb = $("#bSupport");
      if (sb) sb.textContent = h.support?.unread || "";
      document.title = (n ? `(${n}) ` : "") + TITLE;
      const note = $("#railNote");
      if (note) note.textContent = `${h.manager.connected ? "" : `${S.manager === "claude-krish" ? "Claude Krish" : "The manager"} is not connected yet. `}${h.sample ? "Sample content." : ""}`.trim();
    } catch (_) { /* the next tick tries again */ }
  };
  const tick = async () => { await refresh(); setTimeout(tick, 6000); };
  window.addEventListener("echo:changed", refresh);
  tick();
}

/* Clicking or pressing Enter on any picture or name marked data-profile opens that person's profile. */
document.addEventListener("click", e => {
  const el = e.target.closest("[data-profile]");
  if (el) { e.preventDefault(); openProfile(el.dataset.profile); }
});
document.addEventListener("keydown", e => {
  if ((e.key === "Enter" || e.key === " ") && e.target.matches?.("[data-profile][role='button']")) { e.preventDefault(); openProfile(e.target.dataset.profile); }
});

/* Alt+1 to Alt+9 open the first nine menu items. Nothing fires while someone is typing. */
document.addEventListener("keydown", e => {
  if (!e.altKey || e.ctrlKey || e.metaKey || !/^Digit[1-9]$/.test(e.code) || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName || "")) return;
  const button = $$(".rail [data-view]")[Number(e.code.slice(5)) - 1];
  if (button) { e.preventDefault(); button.click(); }
});
