import { api } from "./api.js";
import { S, avatar, fullName } from "./state.js";
import { $, esc, store } from "./util.js";
import { mountThread } from "./thread.js";
import { mountThinking } from "./thinking.js";
import { mountMeetings } from "./meeting.js";
import { openCall } from "./call.js";

const LOCK = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>`;
export const VIDEO = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="6" width="12" height="12" rx="3"/><path d="M15 10.5l6-3v9l-6-3"/></svg>`;

/* The name a room is shown under: a group's own name, the other person for a direct message, "Call · time" for a call chat. */
export function roomTitle(ch) {
  if (ch.kind === "group") return ch.name;
  if (ch.kind === "call") return "Call · " + new Date(ch.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const other = ch.members.find(m => m !== S.me);
  return other ? fullName(other) : "The Board Room";
}

/*
 * One room: a header, a Call button, and two tabs. Chat is the conversation; Thinking shows what the agents in the room are doing about it.
 * opts: title, sub, banner (html under the header), headerExtra (html in the header), placeholder, empty, channel.
 * Returns { destroy(), channel }; call destroy() before showing another screen.
 */
export async function mountRoom(host, cid, opts = {}) {
  const ch = opts.channel || await api(`/channels/${encodeURIComponent(cid)}`);
  const title = opts.title ?? roomTitle(ch), callable = ch.kind !== "call" && !ch.archived && ch.members.includes(S.me);
  let dead = false, timer = null, tab = ["thinking", "meetings"].includes(store.get("roomtab")) ? store.get("roomtab") : "chat";

  host.innerHTML = `<section class="room">
    <div class="thead"><span class="stack">${ch.members.map(m => avatar(m, "sm")).join("")}</span>
      <div class="grow"><h1 class="th1"><span class="t">${esc(title)}</span>${ch.visibility === "private" ? `<span class="chip private" title="Only the people in this conversation can open it">${LOCK} Private</span>` : ""}
        ${ch.archived ? `<span class="chip private">Archived</span>` : ""}</h1>
        <div class="small muted">${esc(opts.sub || "")}</div></div>
      ${opts.headerExtra || ""}
      ${callable ? `<button class="callbtn" id="callBtn" type="button" title="Start a call from this room">${VIDEO}<span id="callLbl">Call</span></button>` : ""}</div>
    ${opts.banner || ""}
    <div class="rtabs" role="tablist" aria-label="Room"><button class="rtab" role="tab" id="tabChat" aria-controls="paneChat" type="button">Chat</button>
      <button class="rtab" role="tab" id="tabThink" aria-controls="paneThink" type="button">Thinking</button>
      <button class="rtab" role="tab" id="tabMeet" aria-controls="paneMeet" type="button">Meetings</button><i class="rind" id="rind" aria-hidden="true"></i></div>
    <div class="rpane" id="paneChat" role="tabpanel" aria-labelledby="tabChat"></div>
    <div class="rpane" id="paneThink" role="tabpanel" aria-labelledby="tabThink" hidden></div>
    <div class="rpane" id="paneMeet" role="tabpanel" aria-labelledby="tabMeet" hidden></div></section>`;

  const thread = await mountThread($("#paneChat", host), cid, { channel: ch, placeholder: opts.placeholder, empty: opts.empty });
  const thinking = mountThinking($("#paneThink", host), cid);
  const meetings = mountMeetings($("#paneMeet", host), cid);

  const TABS = { chat: ["#tabChat", "#paneChat", null], thinking: ["#tabThink", "#paneThink", thinking], meetings: ["#tabMeet", "#paneMeet", meetings] };
  const select = (next, remember = true) => {
    tab = next;
    for (const [name, [btn, pane, part]] of Object.entries(TABS)) {
      const on = name === next;
      $(btn, host).setAttribute("aria-selected", String(on));
      $(pane, host).hidden = !on;
      if (part) on ? part.show() : part.hide();
    }
    const ind = $("#rind", host), now = $(TABS[next][0], host);
    ind.style.width = now.offsetWidth + "px";
    ind.style.transform = `translateX(${now.offsetLeft}px)`;
    if (remember) store.set("roomtab", next);
  };
  for (const [name, [btn]] of Object.entries(TABS)) $(btn, host).onclick = () => select(name);
  $(".rtabs", host).onkeydown = e => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const names = Object.keys(TABS), next = names[(names.indexOf(tab) + (e.key === "ArrowRight" ? 1 : names.length - 1)) % names.length];
    select(next);
    $(TABS[next][0], host).focus();
  };
  requestAnimationFrame(() => select(tab, false));

  /* The Call button turns into "Return to call" while a call from this room is running. */
  async function callState() {
    if (dead || !callable) return;
    try {
      const { call } = await api(`/channels/${encodeURIComponent(cid)}/call`);
      const btn = $("#callBtn", host);
      if (!btn || dead) return;
      btn.classList.toggle("live", !!call);
      $("#callLbl", host).textContent = call ? "Return to Call" : "Call";
    } catch (_) { /* the next check tries again */ }
    if (!dead) timer = setTimeout(callState, 6000);
  }
  if (callable) {
    $("#callBtn", host).onclick = () => openCall(cid, ch, () => { clearTimeout(timer); callState(); });
    callState();
  }

  return { channel: ch, destroy() { dead = true; clearTimeout(timer); thread.destroy(); thinking.destroy(); meetings.destroy(); } };
}
