import { api } from "./api.js";
import { S, agentList, avatar, fullName } from "./state.js";
import { esc } from "./util.js";

const when = iso => new Date(iso + "T12:00:00").toLocaleDateString([], { month: "long", day: "numeric", year: "numeric" });

export async function mount(host) {
  let log = { entries: [] };
  try { log = await api("/changelog"); } catch (_) { /* the rest of the page still helps */ }
  const manager = esc(fullName(S.manager));

  host.innerHTML = `<section class="help"><div class="in">
    <h1>How Echo Employment Agency Works</h1>
    <p class="muted">You talk to one person, ${manager}, who runs the team of agents for you. This page explains the rest, starting with what is new.</p>
    <nav class="toc" aria-label="On this page"><a href="#h-log">What's New</a><a href="#h-start">Start Here</a><a href="#h-rooms">The Rooms</a><a href="#h-team">The Team</a><a href="#h-work">How Work Gets Done</a><a href="#h-now">Not Connected Yet</a></nav>

    <h2 id="h-log">What's New</h2>
    <p class="muted small">Every change gets a version. <b>Major</b> (2.0.0): a major improvement, such as a new agent or new infrastructure. <b>Minor</b> (1.1.0): a feature or a small improvement. <b>Patch</b> (1.0.1): a fix. The newest is first.</p>
    ${log.entries.length ? log.entries.map(e => `<article class="rel"><h3><span class="ver">v${esc(e.version)}</span> ${esc(e.title)} <span class="muted small">${esc(when(e.date))}</span></h3>
        <ul>${e.items.map(i => `<li>${esc(i)}</li>`).join("")}</ul></article>`).join("") : `<p class="empty">The update log could not be loaded.</p>`}

    <h2 id="h-start">Start Here</h2>
    <ol><li>Open the <b>Board Room</b> and tell ${manager} what you need, in plain words.</li>
      <li>${manager} turns it into tickets and gives them to the right agents. Watch them move in <b>Tickets</b>.</li>
      <li>Glance at the strip at the top of the Board Room. It says what the team is working on and, on the right, what is waiting for you.</li>
      <li>When something needs you, it appears under <b>On the Table</b>, and a number shows next to Board Room. Answer it there with one click.</li></ol>

    <h2 id="h-rooms">The Rooms</h2>
    <p><b>The Board Room</b> is your own conversation with ${manager}. Direction is set here, and results, decisions and blockers come back here. On the Table, at the right, lists your decisions, blocked work, what is being worked on and what is next. Hide it with the × if you want more room.</p>
    <p><b>The Chat Room</b> has a direct chat with each agent, the group chats you start, and the chats the agents have with each other. Press + to start a group, and click the name at the top of a group to see or change who is in it. Everyone in a group reads every message. A group has up to 10 members, counting you.</p>
    <p><b>Tickets</b> shows the work in four panes: To do, Working, In review and Done. Drag a card to another pane to change its status, or open it to change anything. A ticket can have sub tasks, and <i>Group by parent</i> lists them under their parent with a progress bar.</p>
    <p><b>Usage</b> lets you choose the exact model each agent runs on, add models to the list, and see how many runs and tokens each agent has used.</p>

    <h2 id="h-team">The Team</h2>
    <div class="team">${agentList().map(a => `<div class="tm">${avatar(a.id)}<div><b>${esc(a.name)}</b> <span class="muted small">${esc(a.title)}</span>
        <p>${esc(a.summary)}</p><p class="small muted">Runs on <code>${esc(a.model_id || "no model set")}</code></p></div></div>`).join("")}</div>

    <h2 id="h-work">How Work Gets Done</h2>
    <ul><li><b>Status and priority are separate.</b> Status says where a ticket is (To do, Working, Blocked, In review, Waiting for you, Done, Cancelled). Priority says how much it matters (Low, Normal, High, Critical).</li>
      <li><b>Done means evidence.</b> A deliverable and the proof it meets the acceptance criteria, not just a message saying it is finished.</li>
      <li><b>Someone else checks the work.</b> A ticket's reviewer can never be its owner.</li>
      <li><b>Blocked says why.</b> A ticket cannot be marked blocked without a reason.</li>
      <li><b>Only you decide what needs you.</b> Questions and work to accept wait under On the Table until you answer.</li></ul>

    <h2 id="h-now">Not Connected Yet</h2>
    <p>The agents are not connected to this screen yet. A message you send is saved, and shows <i>Delivered · waiting for</i> and the agent's name until they can read it. The conversations, tickets and usage you see now are sample content to show how each screen works. This screen runs on this Mac only and has no sign-in yet.</p>
  </div></section>`;

  /* the contents links scroll within the page; the address bar is only for choosing a screen */
  host.querySelector(".toc").onclick = e => {
    const a = e.target.closest("a");
    if (!a) return;
    e.preventDefault();
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    host.querySelector(a.getAttribute("href"))?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
  };

  return { destroy() {} };
}
