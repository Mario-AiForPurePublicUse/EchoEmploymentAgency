import { api } from "./api.js";
import { S, avatar, fullName, person } from "./state.js";
import { $, clock, dayLabel, esc, newKey, skeleton, toast } from "./util.js";

const POLL_MS = 3000;
const SEND = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>`;

/* While nothing answers for the project manager, say so under Krish's last message instead of pretending. */
function receiptText(ch) {
  if (!S.managerStatus.connected) {
    const waiting = ch.members.filter(m => m !== S.me && person(m)?.kind === "agent").map(fullName);
    if (waiting.length) return `Delivered · waiting for ${waiting.join(" and ")}`;
  }
  return "Delivered";
}

/*
 * One persistent conversation: its earlier history on request, new messages that arrive by themselves, and a box to write in.
 * opts: channel (already loaded), placeholder, empty (text for a conversation with nothing in it yet).
 * The header and the tabs belong to the room around it (room.js). Returns { destroy() }; call it before showing another screen.
 */
export async function mountThread(host, cid, opts = {}) {
  const ch = opts.channel || await api(`/channels/${encodeURIComponent(cid)}`);
  const canWrite = ch.members.includes(S.me) && !ch.archived;
  const state = { last: 0, first: 0, lastFrom: null, lastAt: 0, lastDay: "", timer: null, dead: false, key: newKey() };
  const others = ch.members.filter(m => m !== S.me).map(fullName);
  const placeholder = opts.placeholder || `Message ${others.length > 2 ? "the group" : others.join(" and ") || "yourself"}`;

  host.innerHTML = `<div class="chatpane">
    <div class="log" id="log" aria-live="polite">${skeleton()}</div>
    ${canWrite ? `<form class="composer" id="send"><textarea id="text" rows="1" maxlength="4000" aria-label="Message" placeholder="${esc(placeholder)}"></textarea>
        <button class="send" type="submit" aria-label="Send" title="Send">${SEND}</button></form>`
      : ch.archived ? `<p class="watch">This group chat is archived. You can read it, but nobody can write in it. Restore it from the header to carry on.</p>` : ""}
  </div>`;

  const log = $("#log", host);

  const bubble = m => {
    const mine = m.from === S.me, at = new Date(m.at).getTime(), day = dayLabel(m.at);
    let sep = "";
    if (day !== state.lastDay) { state.lastDay = day; state.lastFrom = null; sep = `<div class="day">${esc(day)}</div>`; }
    const cont = state.lastFrom === m.from && at - state.lastAt < 5 * 60000;
    state.lastFrom = m.from; state.lastAt = at;
    return sep + `<div class="msg ${mine ? "me" : ""} ${cont ? "cont" : ""}" data-id="${m.id}" data-from="${esc(m.from)}">
      ${mine ? "" : avatar(m.from)}<div class="body">
        ${cont ? "" : `<div class="meta">${mine ? "" : `<b>${esc(fullName(m.from))}</b>`}<span>${esc(clock(m.at))}</span></div>`}
        <div class="bub" title="${esc(clock(m.at))}">${esc(m.text)}</div></div></div>`;
  };

  const receipt = () => {
    $(".rc", log)?.remove();
    const last = [...log.querySelectorAll(".msg")].at(-1);
    if (last && last.dataset.from === S.me) $(".body", last).insertAdjacentHTML("beforeend", `<div class="rc">${esc(receiptText(ch))}</div>`);
  };

  const append = items => {
    if (!items.length) return;
    const firstBatch = !log.querySelector(".msg"), near = log.scrollHeight - log.scrollTop - log.clientHeight < 140;
    log.querySelector(".empty, .skel")?.remove();
    log.insertAdjacentHTML("beforeend", items.map(bubble).join(""));
    state.last = Math.max(state.last, ...items.map(m => m.id));
    if (!state.first) state.first = Math.min(...items.map(m => m.id));
    receipt();
    if (firstBatch || near) log.scrollTop = log.scrollHeight;
  };

  const earlierButton = more => {
    $("#earlier", log)?.remove();
    if (more) log.insertAdjacentHTML("afterbegin", `<button class="ghost more" id="earlier" type="button">Show Earlier Messages</button>`);
    const button = $("#earlier", log);
    if (button) button.onclick = loadEarlier;
  };

  async function loadEarlier() {
    try {
      const r = await api(`/channels/${encodeURIComponent(cid)}/messages?before=${state.first}&limit=50`);
      const height = log.scrollHeight;
      // earlier messages go above the ones shown, so draw them with a fresh grouping and put the page back where the reader was
      const saved = { ...state }; state.lastFrom = null; state.lastAt = 0; state.lastDay = "";
      const html = r.items.map(bubble).join("");
      Object.assign(state, saved);
      $("#earlier", log)?.remove();
      log.insertAdjacentHTML("afterbegin", html);
      if (r.items.length) state.first = r.items[0].id;
      earlierButton(r.has_more);
      log.scrollTop = log.scrollHeight - height;
    } catch (err) { toast(err.message); }
  }

  async function poll(first = false) {
    if (state.dead) return;
    try {
      const r = await api(`/channels/${encodeURIComponent(cid)}/messages${state.last ? `?after=${state.last}` : ""}`);
      if (state.dead) return;
      if (first) {
        if (!r.items.length) log.innerHTML = `<p class="empty">${esc(opts.empty || "Nothing yet. Say something to start the conversation.")}</p>`;
        earlierButton(r.has_more);
      }
      append(r.items);
    } catch (_) { /* a missed poll is retried on the next tick */ }
    if (!state.dead) state.timer = setTimeout(poll, POLL_MS);
  }
  await poll(true);

  if (canWrite) {
    const box = $("#text", host), form = $("#send", host);
    const grow = () => { box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight, 160) + "px"; };
    box.oninput = grow;
    box.onkeydown = e => {
      if (e.key !== "Enter" || e.isComposing) return;
      const sends = S.user?.preferences?.enter_sends !== false ? !e.shiftKey : (e.metaKey || e.ctrlKey);
      if (sends) { e.preventDefault(); form.requestSubmit(); }
    };
    form.onsubmit = async e => {
      e.preventDefault();
      const text = box.value.trim();
      if (!text) return;
      const button = $(".send", form);
      button.disabled = true;
      try {
        const m = await api(`/channels/${encodeURIComponent(cid)}/messages`, { method: "POST", body: { text }, key: state.key });
        state.key = newKey();                 // the next message is a new request
        box.value = ""; grow();
        S.managerStatus = { ...S.managerStatus, ...m.delivery };
        if (!log.querySelector(`[data-id="${m.id}"]`)) append([m]);
        log.scrollTop = log.scrollHeight;
      } catch (err) { toast(err.message); }          // the same key is kept, so a retry cannot send it twice
      button.disabled = false;
      box.focus();
    };
  }

  return { destroy() { state.dead = true; clearTimeout(state.timer); } };
}
