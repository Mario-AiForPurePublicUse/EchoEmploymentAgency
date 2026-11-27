import { api } from "./api.js";
import { S, avatar, fullName } from "./state.js";
import { $, clock, esc, skeleton } from "./util.js";

const POLL_MS = 2000;
const STATE = { idle: "Idle", working: "Thinking", waiting: "Waiting" };

/*
 * The Thinking tab: what the agents in a room are doing about it, as it happens.
 * It shows only what the intelligence layer has written down. With no model connected it says so and nothing is invented.
 * Returns { show(), hide(), destroy() }. It asks the server only while it is on screen.
 */
export function mountThinking(host, cid) {
  const state = { last: 0, timer: null, dead: false, shown: false, agents: [], brain: null };
  host.innerHTML = `<div class="think"><div class="tstat" id="tstat">${skeleton()}</div>
    <div class="tfeed" id="tfeed" role="log" aria-live="polite" aria-label="What the agents are thinking"></div></div>`;
  const feed = $("#tfeed", host);

  const drawStatus = () => {
    const brain = state.brain, off = brain && !brain.connected;
    $("#tstat", host).innerHTML = `${off ? `<div class="tnote"><span class="pill ps-offline">Not connected</span> <span>${esc(brain.note)} The steps below are what the platform itself recorded.</span></div>` : ""}
      <ul class="tagents">${state.agents.map(a => `<li class="tag ${esc(a.state)} ${off ? "off" : ""}">${avatar(a.id, "sm")}<b>${esc(fullName(a.id))}</b>
        <span class="tstate"><i class="tdot" aria-hidden="true"></i>${esc(off && a.state === "idle" ? "Not connected" : STATE[a.state])}</span></li>`).join("")
        || `<li class="muted small">No AI agent is in this room, so nothing is thinking here.</li>`}</ul>`;
  };

  const line = t => `<div class="tl k-${esc(t.kind)}"><span class="tt">${esc(clock(t.at))}</span><span class="pill tk">${esc(t.label)}</span>
    <span class="tw">${avatar(t.person, "sm", false)}<b>${esc(fullName(t.person))}</b> ${esc(t.text)}</span></div>`;

  async function poll(first = false) {
    if (state.dead || !state.shown) return;
    try {
      const r = await api(`/channels/${encodeURIComponent(cid)}/thinking${state.last ? `?after=${state.last}` : ""}`);
      if (state.dead || !state.shown) return;
      state.agents = r.agents; state.brain = r.brain;
      drawStatus();
      if (first && !r.items.length) feed.innerHTML = `<p class="empty">Nothing yet. When an agent starts on something in this room, each step shows up here as it happens.</p>`;
      if (r.items.length) {
        const near = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 120;
        feed.querySelector(".empty")?.remove();
        feed.insertAdjacentHTML("beforeend", r.items.map(line).join(""));
        state.last = r.items.at(-1).id;
        if (first || near) feed.scrollTop = feed.scrollHeight;
      }
    } catch (_) { /* a missed poll is retried on the next tick */ }
    if (!state.dead && state.shown) state.timer = setTimeout(poll, POLL_MS);
  }

  return {
    show() { if (!state.shown) { state.shown = true; poll(!state.last); } },
    hide() { state.shown = false; clearTimeout(state.timer); },
    destroy() { state.dead = true; state.shown = false; clearTimeout(state.timer); },
  };
}
