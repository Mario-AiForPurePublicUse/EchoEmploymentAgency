import { api } from "./api.js";
import { S, avatar, fullName, nameOf, stack, subagentList } from "./state.js";
import { $, $$, ago, esc, store } from "./util.js";
import { mountThread } from "./thread.js";
import { newGroupDialog } from "./members.js";

const dmId = id => "dm:" + [S.me, id].sort().join("+");
const preview = c => (c.last ? `${nameOf(c.last.from)}: ${c.last.text.slice(0, 80)}` : null);

export async function mount(host) {
  const C = { chs: [], sig: "", sel: store.get("chat"), thread: null, timer: null, dead: false, token: 0 };

  host.innerHTML = `<section class="talk"><aside class="people" aria-label="Chat Room">
      <div class="hrow"><h2>Chat Room</h2><button class="ghost" id="newGrp" type="button" title="Start a group chat" aria-label="Start a group chat">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg></button></div>
      <div id="plist"></div></aside><div class="tcol" id="thread"></div></section>`;

  const recent = (a, b) => (b.last?.at || b.created_at).localeCompare(a.last?.at || a.created_at);

  const listHtml = () => {
    const groups = C.chs.filter(c => c.kind === "group" && !c.archived && c.members.includes(S.me)).sort(recent);
    const archived = C.chs.filter(c => c.kind === "group" && c.archived).sort(recent);
    const between = C.chs.filter(c => c.kind === "dm" && !c.members.includes(S.me)).sort(recent);
    const byId = new Map(C.chs.map(c => [c.id, c]));
    const on = id => (C.sel === id ? "on" : "");
    const chatRow = c => `<button class="person ${on(c.id)}" type="button" data-ch="${esc(c.id)}">${stack(c.members)}
        <span class="who"><span class="nm">${esc(c.kind === "group" ? c.name : c.members.map(fullName).join(" and "))}<span class="tm">${c.last ? esc(ago(c.last.at)) : ""}</span></span>
        <span class="st">${esc(preview(c) || (c.kind === "group" ? "No messages yet" : "No messages yet"))}</span></span></button>`;
    return `${groups.length ? `<h3>Your Group Chats</h3>${groups.map(chatRow).join("")}` : ""}
      <h3>Your Agents</h3>
      ${subagentList().map(a => { const c = byId.get(dmId(a.id));
        return `<button class="person ${on(dmId(a.id))}" type="button" data-ch="${esc(dmId(a.id))}">${avatar(a.id)}
          <span class="who"><span class="nm">${esc(a.name)}<span class="tm">${c?.last ? esc(ago(c.last.at)) : ""}</span></span>
          <span class="st">${esc(c ? preview(c) || a.title : a.title)}</span></span></button>`; }).join("")}
      <h3>Chats Between Agents</h3>
      ${between.length ? between.map(chatRow).join("") : `<p class="empty pad">None yet. Agents open a chat when they need a colleague.</p>`}
      ${archived.length ? `<details ${archived.some(c => c.id === C.sel) ? "open" : ""}><summary>Archived Group Chats (${archived.length})</summary>${archived.map(chatRow).join("")}</details>` : ""}`;
  };

  const paintList = () => {
    $("#plist", host).innerHTML = listHtml();
    $$("[data-ch]", host).forEach(b => b.onclick = () => select(b.dataset.ch));
  };

  /* true when anything the list shows has changed */
  const loadList = async () => {
    const chs = (await api("/channels")).items;
    const sig = chs.map(c => `${c.id}:${c.last?.id || 0}:${c.archived}:${c.members.length}`).join("|");
    if (sig === C.sig) return false;
    C.sig = sig; C.chs = chs;
    return true;
  };

  const validSelection = () => {
    if (C.chs.some(c => c.id === C.sel)) return C.sel;
    const firstGroup = C.chs.find(c => c.kind === "group" && !c.archived && c.members.includes(S.me));
    return firstGroup ? firstGroup.id : subagentList().length ? dmId(subagentList()[0].id) : C.chs[0]?.id;
  };

  async function select(cid) {
    const token = ++C.token;
    C.sel = cid;
    store.set("chat", cid);
    paintList();
    C.thread?.destroy();
    C.thread = null;
    const t = await mountThread($("#thread", host), cid, { onChanged: () => refreshAll() });
    if (token !== C.token || C.dead) t.destroy(); else C.thread = t;
  }

  async function refreshAll() {
    C.sig = "";
    await loadList();
    await select(validSelection());
  }

  $("#newGrp", host).onclick = () => newGroupDialog(async ch => { C.sig = ""; await loadList(); await select(ch.id); });

  await loadList();
  await select(validSelection());

  const tick = () => { C.timer = setTimeout(async () => {
    try { if (await loadList()) paintList(); } catch (_) { /* tried again on the next tick */ }
    if (!C.dead) tick();
  }, 8000); };
  tick();

  return { destroy() { C.dead = true; clearTimeout(C.timer); C.thread?.destroy(); } };
}
