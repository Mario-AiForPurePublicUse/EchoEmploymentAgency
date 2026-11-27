import { api } from "./api.js";
import { S, avatar, person } from "./state.js";
import { $, $$, esc, skeleton, store } from "./util.js";
import { openProfile } from "./profile.js";
import { attentionCount } from "./attention.js";
import * as home from "./home.js";
import * as board from "./board.js";
import * as tasks from "./tasks.js";
import * as org from "./org.js";
import * as settings from "./settings.js";

const VIEWS = { home, board, tasks, org, settings };
const ICON = p => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
const NAV = [
  ["home", "Home", ICON(`<path d="M4 11l8-7 8 7M6 10v9h12v-9"/>`)],
  ["board", "The Board Room", ICON(`<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z"/>`)],
  ["tasks", "Tasks", ICON(`<rect x="4" y="4" width="4" height="16" rx="1.5"/><rect x="10" y="4" width="4" height="10" rx="1.5"/><rect x="16" y="4" width="4" height="13" rx="1.5"/>`)],
  ["org", "Organization", ICON(`<rect x="9" y="3" width="6" height="5" rx="1.5"/><rect x="3" y="16" width="6" height="5" rx="1.5"/><rect x="15" y="16" width="6" height="5" rx="1.5"/><path d="M12 8v4M6 16v-2h12v2"/>`)],
  ["settings", "Settings", ICON(`<circle cx="12" cy="12" r="3"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/>`)],
];
const TITLE = "Echo Employment Agency";

let current = null, token = 0;

export function renderShell() {
  const me = person(S.me);
  $("#root").innerHTML = `<div class="app">
    <nav class="rail" aria-label="Main">
      <div class="brand"><span class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 5h9M8 12h7M8 19h9M8 5v14"/></svg></span>
        <div>Echo Employment Agency<small>Your project, in order <a href="#settings" id="verTag" class="ver" title="What's new"></a></small></div></div>
      ${NAV.map(([id, label, icon]) => `<button class="nav" type="button" data-view="${id}" title="${esc(label)}">${icon}<span class="lbl">${esc(label)}</span>${id === "home" ? `<span class="badge" id="bNeeds" title="Needs your attention"></span>` : ""}</button>`).join("")}
      <div class="railnote" id="railNote"></div>
      <div class="usercard">${avatar(S.me, "", true)}<span class="who"><b>${esc(me?.name || "You")}</b><small>${esc(S.user?.role_label || "")}</small></span>
        <button class="x so" id="signOut" type="button" aria-label="Sign Out" title="Sign Out"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10"/></svg></button></div>
    </nav>
    <button class="railx" id="railX" type="button" aria-label="Collapse the menu" title="Collapse the menu"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg></button>
    <main id="view" tabindex="-1"></main></div>`;

  const app = $(".app");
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
  $("#signOut").onclick = async () => { try { await api("/logout", { method: "POST" }); } catch (_) { /* the page reloads either way */ } location.reload(); };
  api("/changelog").then(c => { if (c.version) $("#verTag").textContent = "v" + c.version; }).catch(() => {});
}

/* Show the screen named in the address bar. Anything else in the address bar is left alone. */
export async function route() {
  const view = location.hash.slice(1);
  if (!VIEWS[view]) { if (!current) location.hash = "#home"; return; }
  const mine = ++token;
  current?.destroy?.();
  current = null;
  $$(".rail [data-view]").forEach(b => b.setAttribute("aria-current", b.dataset.view === view ? "page" : "false"));
  const host = $("#view");
  host.innerHTML = `<div class="pad">${skeleton()}</div>`;
  try {
    const screen = await VIEWS[view].mount(host);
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
