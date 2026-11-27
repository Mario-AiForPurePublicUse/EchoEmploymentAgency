import { api } from "./api.js";
import { S, avatar, person } from "./state.js";
import { $, $$, esc, skeleton, store } from "./util.js";
import * as board from "./board.js";
import * as chat from "./chat.js";
import * as tickets from "./tickets.js";
import * as usage from "./usage.js";
import * as help from "./help.js";

const VIEWS = { board, chat, tickets, usage, help };
const ICON = p => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
const NAV = [
  ["board", "The Board Room", ICON(`<path d="M3 10h18M5 10v8M19 10v8M8 6h8l3 4H5l3-4z"/>`)],
  ["chat", "Chat Room", ICON(`<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z"/>`)],
  ["tickets", "Tickets", ICON(`<rect x="4" y="4" width="7" height="16" rx="2"/><rect x="13" y="4" width="7" height="10" rx="2"/>`)],
  ["usage", "Usage", ICON(`<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>`)],
  ["help", "Help", ICON(`<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17.5v.01"/>`)],
];
const TITLE = "Echo Employment Agency";

let current = null, token = 0;

export function renderShell() {
  const me = person(S.me);
  $("#root").innerHTML = `<div class="app">
    <nav class="rail" aria-label="Main">
      <div class="brand"><span class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 5h9M8 12h7M8 19h9M8 5v14"/></svg></span>
        <div>Echo Employment Agency<small>Your agents, at work <a href="#help" id="verTag" class="ver" title="What's new"></a></small></div></div>
      ${NAV.map(([id, label, icon]) => `<button class="nav" type="button" data-view="${id}" title="${esc(label)}">${icon}<span class="lbl">${esc(label)}</span>${id === "board" ? `<span class="badge" id="bNeeds" title="Waiting for you"></span>` : ""}</button>`).join("")}
      <div class="railnote">Sample content. The agents are not connected yet.</div>
      <div class="usercard">${avatar(S.me)}<span class="who"><b>${esc(me?.name || "You")}</b><small>${esc(me?.title || "")}</small></span></div>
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

  api("/changelog").then(c => { if (c.version) $("#verTag").textContent = "v" + c.version; }).catch(() => {});
}

/* Show the screen named in the address bar. Anything else in the address bar is left alone. */
export async function route() {
  const view = location.hash.slice(1);
  if (!VIEWS[view]) { if (!current) location.hash = "#board"; return; }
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
    if (mine === token) host.innerHTML = `<section class="tickets"><p class="empty">${esc(err.message)}</p></section>`;
  }
}

/* The number next to Board Room: how many things wait for Krish. */
export function startPulse() {
  const refresh = async () => {
    try {
      const tb = await api("/board/table");
      const n = tb.decisions.length;
      const badge = $("#bNeeds");
      if (badge) badge.textContent = n || "";
      document.title = (n ? `(${n}) ` : "") + TITLE;
    } catch (_) { /* the next tick tries again */ }
  };
  const tick = async () => { await refresh(); setTimeout(tick, 6000); };
  window.addEventListener("echo:changed", refresh);
  tick();
}
