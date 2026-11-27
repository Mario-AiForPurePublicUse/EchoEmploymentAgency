import { api } from "./api.js";
import { S, avatar, fullName } from "./state.js";
import { $, esc, skeleton, store } from "./util.js";
import { mountThread } from "./thread.js";
import { bindDecisions, decisionHtml } from "./tickets.js";

const allClear = text => `<div class="allclear"><i aria-hidden="true">✓</i><span>${esc(text)}</span></div>`;

const row = t => `<button type="button" class="trow s-${t.status}" data-open="${t.id}">
  <span class="key">${esc(t.key)}</span><span class="tt">${esc(t.title)}</span>
  <span class="who">${t.owner_id ? avatar(t.owner_id, "sm") + esc(fullName(t.owner_id)) : "Nobody yet"}</span></button>`;

function tableHtml(tb) {
  const manager = fullName(S.manager);
  return `<div class="tsec" style="--c:var(--you)"><h3><span class="dot"></span>Your Decisions${tb.decisions.length ? `<span class="n">${tb.decisions.length}</span>` : ""}</h3>
      ${tb.decisions.length ? `<p class="small muted lead">Only you can decide these.</p>${tb.decisions.map(decisionHtml).join("")}` : allClear("Nothing is waiting for your decision.")}</div>
    <div class="tsec" style="--c:var(--blocked)"><h3><span class="dot"></span>Blocked Work${tb.blocked.length ? `<span class="n">${tb.blocked.length}</span>` : ""}</h3>
      ${tb.blocked.length ? tb.blocked.map(t => `<button type="button" class="trow s-blocked" data-open="${t.id}"><span class="key">${esc(t.key)}</span><span class="tt">${esc(t.title)}</span>
          <span class="why">${esc(t.blocker)}</span></button>`).join("") + `<p class="small muted">${esc(manager)} clears what can be cleared and brings you the rest.</p>` : allClear("Nothing is blocked.")}</div>
    <div class="tsec" style="--c:var(--working)"><h3><span class="dot"></span>Working Now${tb.working.length ? `<span class="n">${tb.working.length}</span>` : ""}</h3>
      ${tb.working.length ? tb.working.map(row).join("") : `<p class="small muted">Nobody is working on a ticket.</p>`}</div>
    <div class="tsec" style="--c:var(--todo)"><h3><span class="dot"></span>Next Up</h3>
      ${tb.next_up.length ? tb.next_up.map(row).join("") : `<p class="small muted">Nothing is waiting to start.</p>`}</div>`;
}

export async function mount(host) {
  const closed = store.get("table") === "0";
  const manager = fullName(S.manager);
  let dead = false, timer = null, thread = null;

  host.innerHTML = `<section class="boardroom ${closed ? "closed" : ""}"><div class="tcol" id="thread"></div>
    <aside class="table" id="table" aria-label="On the Table" ${closed ? "inert" : ""}><div class="tin">
      <div class="th2"><h2>On the Table</h2><button class="x" id="tableX" type="button" aria-label="Hide On the Table" title="Hide">×</button></div>
      <p class="small muted lead">What needs you, and what is stuck.</p><div id="tbody">${skeleton()}</div></div></aside></section>`;

  const room = $(".boardroom", host);
  thread = await mountThread($("#thread", host), "board", {
    title: "The Board Room",
    sub: `Where direction is set. You and ${manager}, your project manager, agree what matters; results, decisions and blockers come back here.`,
    headerExtra: `<button class="tabletog" id="tableTog" type="button" aria-controls="table" aria-expanded="${!closed}">On the Table <span class="n" id="tcount"></span></button>`,
    banner: `<div class="bstat" id="bstat" aria-live="polite"><div class="now">Checking what ${esc(manager)} is doing…</div></div>`,
  });

  const setOpen = open => {
    room.classList.toggle("closed", !open);
    $("#tableTog", host).setAttribute("aria-expanded", String(open));
    $("#table", host).toggleAttribute("inert", !open);
    store.set("table", open ? "1" : "0");
  };
  $("#tableTog", host).onclick = () => setOpen(room.classList.contains("closed"));
  $("#tableX", host).onclick = () => setOpen(false);

  async function refresh(force = false) {
    if (dead) return;
    const body = $("#tbody", host);
    const typing = body.contains(document.activeElement) || [...body.querySelectorAll("textarea")].some(t => t.value);
    if (typing && !force) return;
    let tb;
    try { tb = await api("/board/table"); } catch (_) { return; }
    if (dead) return;
    body.innerHTML = tableHtml(tb);
    bindDecisions(body, () => refresh(true));
    $("#tcount", host).textContent = tb.decisions.length || "";
    const w = tb.working;
    $("#bstat", host).innerHTML = `<div class="now">${w.length
        ? `<b>The team is working</b> on ${w.length} ${w.length === 1 ? "ticket" : "tickets"}: ${esc(w.slice(0, 2).map(t => t.title).join("; "))}${w.length > 2 ? ` and ${w.length - 2} more` : ""}.`
        : `<b>Nobody is working on a ticket.</b> Tell ${esc(manager)} what you need.`}</div>
      <div class="side ${tb.decisions.length ? "you" : ""}">${tb.decisions.length ? `${tb.decisions.length} waiting for you` : "Nothing needed from you"}</div>`;
  }
  await refresh(true);
  const tick = () => { timer = setTimeout(async () => { await refresh(); if (!dead) tick(); }, 6000); };
  tick();

  return { destroy() { dead = true; clearTimeout(timer); thread?.destroy(); } };
}
