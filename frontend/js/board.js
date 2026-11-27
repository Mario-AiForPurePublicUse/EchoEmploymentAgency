import { api } from "./api.js";
import { S, fullName } from "./state.js";
import { $, esc, skeleton, store } from "./util.js";
import { mountRoom } from "./room.js";
import { attentionCount, attentionHtml, bindAttention } from "./attention.js";

/* The Board Room: Krish's private, persistent conversation with Claude Krish, with what needs him on the table beside it. */
export async function mount(host) {
  const closed = store.get("table") === "0", manager = fullName(S.manager);
  let dead = false, timer = null;

  host.innerHTML = `<section class="boardroom ${closed ? "closed" : ""}"><div class="tcol" id="thread"></div>
    <aside class="table" id="table" aria-label="On the Table" ${closed ? "inert" : ""}><div class="tin">
      <div class="th2"><h2>On the Table</h2><button class="x" id="tableX" type="button" aria-label="Hide On the Table" title="Hide">×</button></div>
      <p class="small muted lead">What needs you, and what is stuck.</p><div id="tbody">${skeleton()}</div></div></aside></section>`;

  const room = $(".boardroom", host);
  const thread = await mountRoom($("#thread", host), S.board, {
    title: "The Board Room",
    sub: `Where direction is set. A private conversation between you and ${manager}, kept from one visit to the next.`,
    placeholder: `Tell ${manager} what you need`,
    empty: `Nothing yet. Say what you need and ${manager} will pick it up.`,
    headerExtra: `<button class="tabletog" id="tableTog" type="button" aria-controls="table" aria-expanded="${!closed}">On the Table <span class="n" id="tcount"></span></button>`,
    banner: `<div class="bstat" id="bstat" aria-live="polite"></div>`,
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
    let h;
    try { h = await api("/home"); } catch (_) { return; }
    if (dead) return;
    body.innerHTML = attentionHtml(h.attention);
    bindAttention(body, () => refresh(true));
    const n = attentionCount(h.attention), w = h.counts.active;
    $("#tcount", host).textContent = n || "";
    $("#bstat", host).innerHTML = `<div class="now"><span class="pill ps-${h.manager.connected ? "active" : "offline"}">${h.manager.connected ? "Online" : "Offline"}</span> ${esc(h.manager.note)}</div>
      <div class="side">${w} active · ${n} need${n === 1 ? "s" : ""} you</div>`;
  }
  await refresh(true);
  const tick = () => { timer = setTimeout(async () => { await refresh(); if (!dead) tick(); }, 6000); };
  tick();

  return { destroy() { dead = true; clearTimeout(timer); thread.destroy(); } };
}
