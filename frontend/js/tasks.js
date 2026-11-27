import { api } from "./api.js";
import { S, avatar, fullName } from "./state.js";
import { $, $$, ago, esc, newKey, notifyChange, skeleton, store, toast } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";
import { closeDrawer, drawerIsOpen, openDrawer } from "./drawer.js";

export const STATUS = { requested: "Requested", active: "Active", blocked: "Blocked", in_review: "In Review", completed: "Completed", cancelled: "Cancelled" };
const PRIORITY = { low: "Low", normal: "Normal", high: "High", critical: "Critical" };
const RANK = { critical: 0, high: 1, normal: 2, low: 3 };
const CLOSED = ["completed", "cancelled"];

/* The five panes of work. Dropping a card on a pane gives it that pane's own status. */
const PANES = [
  { id: "requested", label: "Requested", statuses: ["requested"], drop: "requested", empty: "Nothing has been asked for.", color: "var(--todo)" },
  { id: "active", label: "Active", statuses: ["active"], drop: "active", empty: "Nothing is being worked on.", color: "var(--working)" },
  { id: "blocked", label: "Blocked", statuses: ["blocked"], drop: "blocked", empty: "Nothing is stuck.", color: "var(--blocked)" },
  { id: "in_review", label: "In Review", statuses: ["in_review"], drop: "in_review", empty: "Nothing is waiting for review.", color: "var(--review)" },
  { id: "completed", label: "Completed", statuses: ["completed", "cancelled"], drop: "completed", empty: "Nothing finished yet.", color: "var(--done)" },
];

export const pill = status => `<span class="pill st-${status}">${esc(STATUS[status])}</span>`;
const options = (items, current, blank) =>
  (blank ? `<option value="">${esc(blank)}</option>` : "") + items.map(([v, l]) => `<option value="${esc(v)}" ${v === current ? "selected" : ""}>${esc(l)}</option>`).join("");
const peopleOptions = (current, blank = "Nobody yet") => options(S.people.map(p => [p.id, p.name]), current, blank);

function progress(t, all) {
  const kids = all.filter(k => k.parent_id === t.id && k.status !== "cancelled");
  return { total: kids.length, done: kids.filter(k => k.status === "completed").length };
}

/* ------------------------------------------------------------------ one task, in the drawer */

/* Open a task. `onChange` runs after anything about it changes. `ask: "blocked"` opens the "what is blocking it" form straight away. */
export async function openTask(id, onChange, { ask = "" } = {}) {
  let t;
  try { t = await api(`/tasks/${id}`); } catch (err) { return toast(err.message); }
  render(t, ask);

  function render(t, ask = "") {
    const kids = t.children, open = kids.filter(k => !CLOSED.includes(k.status)).length;
    const d = openDrawer(`<div class="dhead"><div><span class="key">${esc(t.key)}</span> ${pill(t.status)} <span class="pill pr-${t.priority}">${esc(PRIORITY[t.priority])} priority</span></div>
        <button class="x" type="button" id="dX" aria-label="Close the task">×</button></div>
      ${t.parent ? `<p class="crumb"><a href="#" id="toParent">↳ ${esc(t.parent.key)} · ${esc(t.parent.title)}</a></p>` : ""}
      <input class="dtitle" id="fTitle" value="${esc(t.title)}" maxlength="200" aria-label="Title">
      <div class="dgrid">
        <label>Status<select id="fStatus">${options(Object.entries(STATUS), t.status)}</select></label>
        <label>Priority<select id="fPriority">${options(Object.entries(PRIORITY), t.priority)}</select></label>
        <label>Owner<select id="fOwner">${peopleOptions(t.owner_id)}</select></label>
        <label>Reviewer<select id="fReviewer">${peopleOptions(t.reviewer_id)}</select></label>
      </div>
      <div id="statusAsk"></div>
      ${t.status === "blocked" ? `<div class="note blocked"><b>Blocked.</b> ${esc(t.blocker)}</div>` : ""}
      <label class="fieldv">Description<textarea id="fDesc" rows="3" maxlength="4000" placeholder="What needs doing, and what counts as done?">${esc(t.description)}</textarea></label>
      <h3>Sub Tasks ${kids.length ? `<span class="muted">${kids.length - open} of ${kids.length} done</span>` : ""}</h3>
      ${kids.length ? `<ul class="kids">${kids.map(k => `<li><a href="#" data-kid="${k.id}"><span class="key">${esc(k.key)}</span> ${esc(k.title)}</a>
          <span class="who">${pill(k.status)}${k.owner_id ? avatar(k.owner_id, "sm", false) + esc(fullName(k.owner_id)) : "Nobody yet"}</span></li>`).join("")}</ul>` : `<p class="empty">No sub tasks yet.</p>`}
      <form class="inline" id="kidForm"><input id="kidTitle" maxlength="200" placeholder="Add a sub task" aria-label="New sub task title">
        <select id="kidOwner" aria-label="Owner of the new sub task">${peopleOptions(null)}</select><button class="btn quiet" type="submit">Add</button></form>
      <h3>History</h3>
      <ul class="events">${t.events.slice().reverse().map(e => `<li class="${e.kind === "task_comment" ? "comment" : ""}"><span class="when">${esc(ago(e.at))}</span>${e.kind === "task_comment" ? `<b>${esc(fullName(e.actor_id))}</b> ` : ""}${esc(e.text)}</li>`).join("")}</ul>
      <form class="inline" id="cmtForm"><input id="cmtText" maxlength="2000" placeholder="Add a comment" aria-label="Comment"><button class="btn quiet" type="submit">Post</button></form>`,
      { label: `Task ${t.key}`, closed: onChange });
    wire(t, d);
    if (ask === "blocked") showBlockedForm(d, t);
  }

  function showBlockedForm(d, t) {
    $("#statusAsk", d).innerHTML = `<form class="inline" id="stForm"><input id="stText" maxlength="500" placeholder="What is blocking it?" aria-label="What is blocking it?" required>
      <button class="btn" type="submit">Mark Blocked</button><button class="btn quiet" type="button" id="stNo">Cancel</button></form>`;
    $("#stText", d).focus();
    $("#stForm", d).onsubmit = ev => { ev.preventDefault(); save(d, t, { status: "blocked", blocker: $("#stText", d).value }); };
    $("#stNo", d).onclick = () => render(t);
  }

  async function save(d, t, fields) {
    try { const next = await api(`/tasks/${t.id}`, { method: "PATCH", body: fields }); notifyChange(); render(next); }
    catch (err) { toast(err.message); render(t); }
  }

  function wire(t, d) {
    $("#dX", d).onclick = closeDrawer;
    $("#dX", d).focus();
    const parent = $("#toParent", d);
    if (parent) parent.onclick = e => { e.preventDefault(); openTask(t.parent.id, onChange); };
    $$("[data-kid]", d).forEach(a => a.onclick = e => { e.preventDefault(); openTask(Number(a.dataset.kid), onChange); });
    $("#fTitle", d).onchange = e => save(d, t, { title: e.target.value });
    $("#fDesc", d).onchange = e => save(d, t, { description: e.target.value });
    $("#fPriority", d).onchange = e => save(d, t, { priority: e.target.value });
    $("#fOwner", d).onchange = e => save(d, t, { owner_id: e.target.value || null });
    $("#fReviewer", d).onchange = e => save(d, t, { reviewer_id: e.target.value || null });
    $("#fStatus", d).onchange = e => e.target.value === "blocked" ? showBlockedForm(d, t) : save(d, t, { status: e.target.value });
    let kidKey = newKey(), commentKey = newKey();
    $("#kidForm", d).onsubmit = async e => {
      e.preventDefault();
      const title = $("#kidTitle", d).value.trim();
      if (!title) return;
      try { await api("/tasks", { method: "POST", body: { title, parent_id: t.id, owner_id: $("#kidOwner", d).value || null }, key: kidKey }); kidKey = newKey(); notifyChange(); render(await api(`/tasks/${t.id}`)); }
      catch (err) { toast(err.message); }
    };
    $("#cmtForm", d).onsubmit = async e => {
      e.preventDefault();
      const text = $("#cmtText", d).value.trim();
      if (!text) return;
      try { const next = await api(`/tasks/${t.id}/comments`, { method: "POST", body: { text }, key: commentKey }); commentKey = newKey(); render(next); }
      catch (err) { toast(err.message); }
    };
  }
}

/* ------------------------------------------------------------------ the Tasks screen */

function newTaskDialog(all, onCreated) {
  const open = all.filter(t => !CLOSED.includes(t.status)), key = newKey();
  const card = openDialog(`<form id="ntForm"><div class="top"><div><h2>New Task</h2><div class="sub">It starts as Requested and is written to the activity log.</div></div>
      <button class="x" type="button" id="ntX" aria-label="Close">×</button></div>
    <label class="field">Title<input id="ntTitle" maxlength="200" required placeholder="What needs doing?"></label>
    <label class="field">Description<textarea id="ntDesc" rows="3" maxlength="4000" placeholder="What counts as done?"></textarea></label>
    <div class="two"><label class="field">Owner<select id="ntOwner">${peopleOptions(S.manager)}</select></label>
      <label class="field">Reviewer<select id="ntReviewer">${peopleOptions(null)}</select></label></div>
    <div class="two"><label class="field">Priority<select id="ntPriority">${options(Object.entries(PRIORITY), "normal")}</select></label>
      <label class="field">Sub Task of<select id="ntParent">${options(open.map(t => [String(t.id), `${t.key} · ${t.title}`]), "", "Nothing, it stands alone")}</select></label></div>
    <div class="acts"><button class="btn" type="submit" id="ntGo">Create Task</button><button class="btn quiet" type="button" id="ntNo">Cancel</button></div></form>`, { label: "New Task" });
  $("#ntX", card).onclick = $("#ntNo", card).onclick = closeDialog;
  $("#ntForm", card).onsubmit = async e => {
    e.preventDefault();
    $("#ntGo", card).disabled = true;
    try {
      const t = await api("/tasks", { method: "POST", key, body: {
        title: $("#ntTitle", card).value, description: $("#ntDesc", card).value, priority: $("#ntPriority", card).value,
        owner_id: $("#ntOwner", card).value || null, reviewer_id: $("#ntReviewer", card).value || null,
        parent_id: $("#ntParent", card).value ? Number($("#ntParent", card).value) : null } });
      closeDialog();
      toast(`${t.key} created.`);
      notifyChange();
      onCreated();
    } catch (err) { toast(err.message); $("#ntGo", card).disabled = false; }
  };
}

export async function mount(host) {
  const T = { all: [], q: "", owner: "", focus: "", dragging: false, timer: null, dead: false, askKey: newKey(),
    sort: store.get("taskSort", "attention"), cancelled: store.get("taskCancelled") === "1", grouped: store.get("taskGroup") === "1", doneAll: false };
  const manager = fullName(S.manager);

  host.innerHTML = `<section class="tasks">
    <div class="th"><h1>Tasks</h1><button class="btn" id="newT" type="button">New Task</button></div>
    <form class="ask" id="ask"><input id="askText" maxlength="2000" placeholder="What do you need done? ${esc(manager)} turns it into tasks." aria-label="What do you need done?">
      <button class="btn" type="submit">Ask ${esc(manager)}</button></form>
    <div class="tsum" id="tsum" role="group" aria-label="Show only"></div>
    <div class="tgbar"><input type="search" id="tkQ" placeholder="Find a task" aria-label="Find a task by its title">
      <label>Owner <select id="tkOwner" aria-label="Show one owner's tasks"><option value="">Everyone</option>${S.people.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>
      <label>Sort <select id="tkSort" aria-label="Sort tasks">${options([["attention", "Needs Attention First"], ["updated", "Recently Updated"], ["priority", "Priority"], ["oldest", "Oldest First"]], T.sort)}</select></label>
      <label><input type="checkbox" id="tkCan" ${T.cancelled ? "checked" : ""}> Show Cancelled</label>
      <label><input type="checkbox" id="tkGroup" ${T.grouped ? "checked" : ""}> Group by Parent</label></div>
    <div id="tview">${skeleton()}</div></section>`;

  const rank = t => (t.status === "blocked" ? 0 : t.status === "in_review" ? 1 : 2);
  const SORTS = {
    attention: (a, b) => rank(a) - rank(b) || RANK[a.priority] - RANK[b.priority] || b.updated_at.localeCompare(a.updated_at),
    updated: (a, b) => b.updated_at.localeCompare(a.updated_at),
    priority: (a, b) => RANK[a.priority] - RANK[b.priority] || a.id - b.id,
    oldest: (a, b) => a.id - b.id,
  };
  const FOCUS = {
    blocked: ["Blocked", t => t.status === "blocked"],
    review: ["Needs Review", t => t.status === "in_review"],
    high: ["High Priority", t => ["high", "critical"].includes(t.priority) && !CLOSED.includes(t.status)],
  };

  const visible = () => {
    const q = T.q.toLowerCase();
    return T.all.filter(t => (T.cancelled || t.status !== "cancelled") && (!T.owner || t.owner_id === T.owner) && (!T.focus || FOCUS[T.focus][1](t)) &&
      (!q || `${t.key} ${t.title} ${t.description}`.toLowerCase().includes(q))).sort(SORTS[T.sort]);
  };

  /* A card says only what its pane does not already say: no status pill when the pane is the status, no priority unless it stands out. */
  const card = (t, pane = null) => {
    const p = progress(t, T.all), parent = t.parent_id && T.all.find(x => x.id === t.parent_id), showStatus = !pane || t.status !== pane.statuses[0];
    return `<div class="tk s-${t.status}" role="button" tabindex="0" draggable="true" data-open="${t.id}" aria-label="${esc(t.key)}: ${esc(t.title)}. ${esc(STATUS[t.status])}. ${esc(PRIORITY[t.priority])} priority">
      <div class="k"><span class="key">${esc(t.key)}</span>${["high", "critical"].includes(t.priority) ? `<span class="pill pr-${t.priority}">${esc(PRIORITY[t.priority])}</span>` : ""}</div>
      <div class="t">${esc(t.title)}</div>
      ${t.status === "blocked" && t.blocker ? `<div class="why">${esc(t.blocker)}</div>` : ""}
      <div class="ft">${t.owner_id ? avatar(t.owner_id, "sm", false) + esc(fullName(t.owner_id)) : "Nobody yet"}${showStatus ? `<span class="sp">${pill(t.status)}</span>` : ""}</div>
      ${p.total ? `<div class="subs"><span class="bar"><i style="width:${Math.round(100 * p.done / p.total)}%"></i></span>${p.done} of ${p.total} sub tasks done</div>` : ""}
      ${parent ? `<div class="crumb">↳ ${esc(parent.key)} · ${esc(parent.title)}</div>` : ""}</div>`;
  };

  const panesHtml = list => `<div class="cols five">${PANES.map(p => {
    let items = list.filter(t => p.statuses.includes(t.status));
    const total = items.length;
    if (p.id === "completed" && !T.doneAll && total > 8) items = items.slice(0, 8);
    return `<section class="col" data-pane="${p.id}" style="--c:${p.color}" aria-label="${esc(p.label)}"><h2>${esc(p.label)}<span class="n">${total}</span></h2>
      <div class="drop">${items.map(t => card(t, p)).join("") || `<p class="empty">${esc(p.empty)}</p>`}
      ${p.id === "completed" && total > 8 && !T.doneAll ? `<button class="ghost more" type="button" id="doneAll">Show All ${total}</button>` : ""}</div></section>`;
  }).join("")}</div>`;

  const groupedHtml = list => {
    const byId = new Map(T.all.map(t => [t.id, t]));
    const rootOf = t => { let c = t; while (c.parent_id && byId.has(c.parent_id)) c = byId.get(c.parent_id); return c; };
    const depthOf = t => { let n = 0, c = t; while (c.parent_id && byId.has(c.parent_id)) { n++; c = byId.get(c.parent_id); } return n; };
    const groups = new Map(), loose = [], hasKids = new Set(T.all.filter(t => t.parent_id).map(t => t.parent_id));
    for (const t of list) {
      const r = rootOf(t);
      if (r.id === t.id && !hasKids.has(t.id)) { loose.push(t); continue; }
      if (!groups.has(r.id)) groups.set(r.id, []);
      groups.get(r.id).push(t);
    }
    const inTreeOrder = (rootId, items) => {
      const out = [], shown = new Set(items.map(i => i.id));
      const walk = id => { if (shown.has(id)) out.push(byId.get(id)); T.all.filter(k => k.parent_id === id).forEach(k => walk(k.id)); };
      walk(rootId);
      return out;
    };
    const html = [...groups.entries()].map(([rootId, items]) => {
      const root = byId.get(rootId), p = progress(root, T.all);
      return `<details open><summary><span class="key">${esc(root.key)}</span> ${esc(root.title)}<span class="pill">${p.done} of ${p.total} done</span>
        <span class="bar"><i style="width:${p.total ? Math.round(100 * p.done / p.total) : 0}%"></i></span></summary>
        <div class="gkids">${inTreeOrder(rootId, items).map(t => `<div style="margin-left:${Math.min(depthOf(t), 4) * 20}px">${card(t)}</div>`).join("")}</div></details>`;
    }).join("");
    return html + (loose.length ? `<h2 class="other">Single Tasks <span class="muted">${loose.length}</span></h2><div class="gkids">${loose.map(t => card(t)).join("")}</div>` : "") || `<p class="empty">No tasks match.</p>`;
  };

  const draw = () => {
    if (T.dead || T.dragging) return;
    const open = T.all.filter(t => !CLOSED.includes(t.status));
    $("#tsum", host).innerHTML = Object.entries(FOCUS).map(([k, [label, fn]]) =>
      `<button type="button" class="chip" data-focus="${k}" aria-pressed="${T.focus === k}">${esc(label)}<span class="n">${open.filter(fn).length}</span></button>`).join("");
    $("#tview", host).innerHTML = T.grouped ? groupedHtml(visible()) : panesHtml(visible());
    bindView();
  };

  const bindView = () => {
    const view = $("#tview", host);
    $$("[data-open]", view).forEach(el => {
      el.onclick = () => openTask(Number(el.dataset.open), load);
      el.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.click(); } };
      el.ondragstart = e => { T.dragging = true; e.dataTransfer.setData("text/plain", el.dataset.open); e.dataTransfer.effectAllowed = "move"; el.classList.add("lift"); };
      el.ondragend = () => { T.dragging = false; el.classList.remove("lift"); $$(".col.over", view).forEach(c => c.classList.remove("over")); };
    });
    $$("[data-pane]", view).forEach(col => {
      col.ondragover = e => { e.preventDefault(); col.classList.add("over"); };
      col.ondragleave = e => { if (!col.contains(e.relatedTarget)) col.classList.remove("over"); };
      col.ondrop = async e => {
        e.preventDefault(); col.classList.remove("over"); T.dragging = false;
        const id = Number(e.dataTransfer.getData("text/plain")), pane = PANES.find(p => p.id === col.dataset.pane), t = T.all.find(x => x.id === id);
        if (!t || pane.statuses.includes(t.status)) return draw();
        if (pane.drop === "blocked") { openTask(id, load, { ask: "blocked" }); return; }       // it needs a reason, so ask for it
        try { await api(`/tasks/${id}`, { method: "PATCH", body: { status: pane.drop } }); toast(`${t.key} moved to ${pane.label}.`); notifyChange(); }
        catch (err) { toast(err.message); }
        load();
      };
    });
    const more = $("#doneAll", view);
    if (more) more.onclick = () => { T.doneAll = true; draw(); };
  };

  async function load() {
    try { T.all = (await api("/tasks")).items; draw(); }
    catch (err) { if (!T.all.length) $("#tview", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  }
  const tick = () => { if (T.dead) return; T.timer = setTimeout(async () => { if (!drawerIsOpen()) await load(); tick(); }, 8000); };

  $("#newT", host).onclick = () => newTaskDialog(T.all, load);
  $("#ask", host).onsubmit = async e => {
    e.preventDefault();
    const box = $("#askText", host), text = box.value.trim();
    if (!text) return;
    try { await api(`/channels/${encodeURIComponent(S.board)}/messages`, { method: "POST", body: { text }, key: T.askKey }); T.askKey = newKey(); box.value = ""; toast(`Saved in the Board Room for ${manager}.`); }
    catch (err) { toast(err.message); }
  };
  $("#tsum", host).onclick = e => { const b = e.target.closest("[data-focus]"); if (b) { T.focus = T.focus === b.dataset.focus ? "" : b.dataset.focus; draw(); } };
  $("#tkQ", host).oninput = e => { T.q = e.target.value.trim(); draw(); };
  $("#tkOwner", host).onchange = e => { T.owner = e.target.value; draw(); };
  $("#tkSort", host).onchange = e => { T.sort = e.target.value; store.set("taskSort", T.sort); draw(); };
  $("#tkCan", host).onchange = e => { T.cancelled = e.target.checked; store.set("taskCancelled", T.cancelled ? "1" : "0"); draw(); };
  $("#tkGroup", host).onchange = e => { T.grouped = e.target.checked; store.set("taskGroup", T.grouped ? "1" : "0"); draw(); };

  await load();
  tick();
  return { destroy() { T.dead = true; clearTimeout(T.timer); closeDrawer(); } };
}
