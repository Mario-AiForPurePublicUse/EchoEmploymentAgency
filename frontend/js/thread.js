import { api } from "./api.js";
import { S, avatar, fullName, nameOf, person, stack } from "./state.js";
import { $, clock, dayLabel, esc, skeleton, toast } from "./util.js";
import { confirmDialog } from "./dialog.js";
import { openMembers } from "./members.js";

const POLL_MS = 3000;
const SEND_ICON = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>`;

function describe(ch) {
  const withMe = ch.members.includes(S.me);
  if (ch.kind === "board") return { title: "The Board Room", sub: "" };
  if (ch.kind === "group") {
    const names = ch.members.map(m => nameOf(m)).join(", ");
    return { title: ch.name, sub: ch.archived ? "Archived. Kept here for the record." : `${names}.${ch.purpose ? " " + ch.purpose : ""}` };
  }
  const others = ch.members.filter(m => m !== S.me);
  return { title: others.map(fullName).join(" and "), sub: withMe ? (person(others[0])?.title || "") : "A conversation between agents. You can read it, and only they write in it." };
}

/* Names to show under Krish's last message while the agents are not connected. */
function waitingFor(ch) {
  const agents = ch.members.filter(m => m !== S.me && person(m)?.kind === "agent").map(fullName);
  if (!agents.length) return "";
  return agents.length <= 2 ? agents.join(" and ") : `${agents[0]} and ${agents.length - 1} more`;
}

/*
 * One conversation: header, messages that arrive by themselves, and a box to write in.
 * opts: title, sub, banner (html shown under the header), headerExtra (html), onChanged (called after members change or archive).
 * Returns { destroy() }; call it before showing another view.
 */
export async function mountThread(host, cid, opts = {}) {
  const ch = await api(`/channels/${encodeURIComponent(cid)}`);
  const d = describe(ch);
  const title = opts.title ?? d.title, sub = opts.sub ?? d.sub;
  const canWrite = ch.members.includes(S.me) && !ch.archived;
  const hasMembers = ch.kind !== "dm";
  const state = { last: 0, lastFrom: null, lastAt: 0, lastDay: "", timer: null, dead: false };

  host.innerHTML = `<section class="thread">
    <div class="thead">${stack(ch.members)}
      <div class="grow"><h1 class="th1">${hasMembers
        ? `<button class="ttl" id="ttl" aria-label="${esc(title)}, ${ch.members.length} members. See who is in it"><span class="t">${esc(title)}</span><span class="cnt">${ch.members.length} members</span></button>`
        : `<span class="t">${esc(title)}</span>`}</h1>
        <div class="small muted">${esc(sub)}</div></div>
      ${opts.headerExtra || ""}
      ${ch.kind === "group" && canWrite ? `<button class="ghost" id="arc" type="button">Archive</button>` : ""}</div>
    ${opts.banner || ""}
    <div class="log" id="log" aria-live="polite">${skeleton()}</div>
    ${canWrite
      ? `<form class="composer" id="send"><textarea id="text" rows="1" maxlength="4000" aria-label="Message"
           placeholder="${esc(ch.kind === "board" ? `Tell ${fullName(S.manager)} what you need` : `Message ${title}`)}"></textarea>
         <button class="send" type="submit" aria-label="Send" title="Send">${SEND_ICON}</button></form>`
      : `<div class="watch">${ch.archived ? "This group chat is archived. It is kept here for the record." : "Only the agents in this chat write here."}</div>`}
  </section>`;

  const log = $("#log", host);

  const bubble = m => {
    const mine = m.from === S.me;
    const at = new Date(m.at).getTime();
    const day = dayLabel(m.at);
    let sep = "";
    if (day !== state.lastDay) { state.lastDay = day; state.lastFrom = null; sep = `<div class="day">${esc(day)}</div>`; }
    const cont = state.lastFrom === m.from && at - state.lastAt < 5 * 60000;
    state.lastFrom = m.from; state.lastAt = at;
    return sep + `<div class="msg ${mine ? "me" : ""} ${cont ? "cont" : ""}" data-from="${esc(m.from)}" style="--c:${esc(person(m.from)?.color || "#6B7C78")}">
      ${mine ? "" : avatar(m.from)}<div class="body">
        ${cont ? "" : `<div class="meta">${mine ? "" : `<b>${esc(fullName(m.from))}</b>`}<span>${esc(clock(m.at))}</span></div>`}
        <div class="bub" title="${esc(clock(m.at))}">${esc(m.text)}</div></div></div>`;
  };

  const receipt = () => {
    $(".rc", log)?.remove();
    const last = [...log.querySelectorAll(".msg")].at(-1);
    if (!last || last.dataset.from !== S.me) return;
    const who = waitingFor(ch);
    $(".body", last).insertAdjacentHTML("beforeend", `<div class="rc">${who ? `Delivered · waiting for ${esc(who)}` : "Delivered"}</div>`);
  };

  const append = items => {
    if (!items.length) return;
    const firstBatch = !log.querySelector(".msg");
    const near = log.scrollHeight - log.scrollTop - log.clientHeight < 140;
    log.querySelector(".empty, .skel")?.remove();
    log.insertAdjacentHTML("beforeend", items.map(bubble).join(""));
    state.last = Math.max(state.last, ...items.map(m => m.id));
    receipt();
    if (firstBatch || near) log.scrollTop = log.scrollHeight;
  };

  async function poll(first = false) {
    if (state.dead) return;
    try {
      const r = await api(`/channels/${encodeURIComponent(cid)}/messages${state.last ? `?after=${state.last}` : ""}`);
      if (state.dead) return;
      if (first && !r.items.length) log.innerHTML = `<p class="empty">${ch.kind === "board" ? `Nothing yet. Say what you need and ${esc(fullName(S.manager))} will put the team on it.` : "No messages yet."}</p>`;
      append(r.items);
    } catch (_) { /* a missed poll is retried on the next tick */ }
    if (!state.dead) state.timer = setTimeout(poll, POLL_MS);
  }
  await poll(true);

  if (canWrite) {
    const box = $("#text", host), form = $("#send", host);
    const grow = () => { box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight, 160) + "px"; };
    box.oninput = grow;
    box.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } };
    form.onsubmit = async e => {
      e.preventDefault();
      const text = box.value.trim();
      if (!text) return;
      const btn = $(".send", form);
      btn.disabled = true;
      try {
        const m = await api(`/channels/${encodeURIComponent(cid)}/messages`, { method: "POST", body: { text } });
        box.value = ""; grow();
        append([m]);
        log.scrollTop = log.scrollHeight;
      } catch (err) { toast(err.message); }
      btn.disabled = false;
      box.focus();
    };
  }

  const ttl = $("#ttl", host);
  if (ttl) ttl.onclick = () => openMembers(cid, opts.onChanged);
  const arc = $("#arc", host);
  if (arc) arc.onclick = async () => {
    if (!await confirmDialog("Archive This Group Chat?", "It stays readable, but nobody can write in it any more.", "Archive")) return;
    try { await api(`/channels/${encodeURIComponent(cid)}/archive`, { method: "POST" }); toast("Archived."); opts.onChanged?.(); }
    catch (err) { toast(err.message); }
  };

  return { destroy() { state.dead = true; clearTimeout(state.timer); } };
}
