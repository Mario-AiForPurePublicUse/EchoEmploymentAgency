import { api } from "./api.js";
import { S, avatar, fullName, inConversations, person, stack } from "./state.js";
import { $, $$, ago, enter, esc, skeleton, store, toast } from "./util.js";
import { mountRoom, roomTitle } from "./room.js";
import { membersDialog, newGroupDialog } from "./groups.js";

const enc = encodeURIComponent;
const BACK = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>`;
const PLUS = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>`;

/*
 * Chat Rooms: a direct message with everyone in the organization, the group chats you start, and the chat rooms made for
 * each call. Every room has a Chat tab and a Thinking tab, and a Call button.
 */
export async function mount(host) {
  let channels = [], room = null, selected = store.get("room"), dead = false, timer = null, opening = 0;

  host.innerHTML = `<section class="chats"><aside class="rooms" aria-label="Chat rooms"><div class="rhead"><h1>Chat Rooms</h1>
      <button class="btn quiet withicon" id="newGroup" type="button">${PLUS}New Group</button></div><div class="rlist" id="rlist">${skeleton()}</div></aside>
    <div class="rmain" id="rmain"><p class="empty pad">Choose a conversation.</p></div></section>`;
  const chats = $(".chats", host);
  enter(chats);

  /* The direct conversation between you and someone: the Board Room for Claude Krish, otherwise a direct room once it exists. */
  const dmWith = id => channels.find(c => (c.kind === "board" || c.kind === "direct") && c.members.length === 2 && c.members.includes(id) && c.members.includes(S.me));
  const preview = c => c?.last ? `${c.last.from === S.me ? "You: " : ""}${c.last.text}` : "";
  const row = (key, lead, name, sub, c) => `<button class="rrow" type="button" data-key="${esc(key)}" aria-current="${key === selected}">${lead}<span class="who"><b>${esc(name)}</b>
      <small>${esc(sub)}</small></span><span class="when">${c?.last ? esc(ago(c.last.at)) : ""}</span></button>`;

  function drawList() {
    const others = S.people.filter(p => p.id !== S.me && inConversations(p));
    const groups = channels.filter(c => c.kind === "group"), live = groups.filter(c => !c.archived), old = groups.filter(c => c.archived);
    const calls = channels.filter(c => c.kind === "call");
    const grp = c => row("channel:" + c.id, stack(c.members), c.name, preview(c) || `${c.members.length} people`, c);
    $("#rlist", host).innerHTML = `
      <h2 class="rsec">Direct Messages</h2>${others.map(p => { const c = dmWith(p.id); return row(c ? "channel:" + c.id : "person:" + p.id, avatar(p.id, "", false), p.name, preview(c) || p.job_title, c); }).join("")}
      <h2 class="rsec">Group Chats</h2>${live.map(grp).join("") || `<p class="rnone">None yet. Start one with New Group.</p>`}
      ${old.length ? `<details class="rarch"><summary>Archived <span class="n">${old.length}</span></summary>${old.map(grp).join("")}</details>` : ""}
      ${calls.length ? `<h2 class="rsec">Calls</h2>${calls.map(c => row("channel:" + c.id, `<span class="av callav" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="6" width="12" height="12" rx="3"/><path d="M15 10.5l6-3v9l-6-3"/></svg></span>`, roomTitle(c), preview(c) || c.members.filter(m => m !== S.me).map(fullName).join(", "), c)).join("")}` : ""}`;
    $$(".rrow", host).forEach(b => b.onclick = () => select(b.dataset.key));
  }

  async function load() {
    channels = (await api("/channels")).items;
    if (!dead) drawList();
  }

  async function select(key) {
    const mine = ++opening;
    selected = key;
    store.set("room", key);
    $$(".rrow", host).forEach(b => b.setAttribute("aria-current", String(b.dataset.key === key)));
    let id = key.slice(key.indexOf(":") + 1);
    try {
      if (key.startsWith("person:")) {                    // the first message to someone starts the direct conversation
        const ch = await api("/channels/direct", { method: "POST", body: { person: id } });
        channels = [ch, ...channels.filter(c => c.id !== ch.id)];
        id = ch.id; selected = "channel:" + id; store.set("room", selected);
        drawList();
      }
      const ch = await api(`/channels/${enc(id)}`);
      if (dead || mine !== opening) return;
      room?.destroy();
      const group = ch.kind === "group", other = ch.members.find(m => m !== S.me);
      $("#rmain", host).innerHTML = "";
      room = await mountRoom($("#rmain", host), id, {
        channel: ch,
        sub: group ? `${ch.members.map(fullName).join(", ")}` : ch.kind === "call" ? "The chat room made for this call. It stays after the call ends." :
          ch.kind === "board" ? `Your private conversation with ${fullName(other)}. It is also your Board Room.` : person(other)?.job_title || "",
        headerExtra: `<button class="rback" id="rBack" type="button" aria-label="Back to the list" title="Back">${BACK}</button>
          ${group ? `<button class="btn quiet" id="rPeople" type="button">${ch.archived ? "Archived · " : ""}${ch.members.length} People</button>` : ""}`,
        placeholder: ch.kind === "board" ? `Tell ${fullName(other)} what you need` : undefined,
        empty: ch.kind === "call" ? "Nothing was written in this call." : group ? "Nothing yet. Say something to the group." : `Nothing yet. Say hello to ${fullName(other)}.`,
      });
      chats.classList.add("showing");
      $("#rBack", host).onclick = () => chats.classList.remove("showing");
      const people = $("#rPeople", host);
      if (people) people.onclick = () => membersDialog(ch, async () => { await load(); select("channel:" + id); });
    } catch (err) { toast(err.message); }
  }

  $("#newGroup", host).onclick = () => newGroupDialog(async ch => { await load(); select("channel:" + ch.id); });

  await load();
  const first = selected && $(`.rrow[data-key="${CSS.escape(selected)}"]`, host) ? selected : $(".rrow", host)?.dataset.key;
  if (first) { chats.classList.remove("showing"); await select(first); chats.classList.remove("showing"); }
  const tick = () => { timer = setTimeout(async () => { try { await load(); } catch (_) { /* tried again next time */ } if (!dead) tick(); }, 6000); };
  tick();

  return { destroy() { dead = true; clearTimeout(timer); room?.destroy(); } };
}
