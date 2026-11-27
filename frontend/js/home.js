import { api } from "./api.js";
import { S, avatar, fullName, person } from "./state.js";
import { $, $$, ago, enter, esc, skeleton } from "./util.js";
import { attentionCount, attentionHtml, bindAttention } from "./attention.js";
import { STATUS, openTask } from "./tasks.js";
import { announcementsHtml, bindAnnouncements } from "./announce.js";

const GLANCE = ["requested", "active", "blocked", "in_review", "completed"];

function greeting() {
  const hour = new Date().getHours();
  return `Good ${hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}, ${S.user?.name || "there"}.`;
}

/* Home: how work stands, what needs Krish, and what just happened. */
export async function mount(host) {
  let dead = false, timer = null;
  host.innerHTML = `<section class="home"><div class="th"><div><h1>Home</h1><p class="lede" id="greet">${esc(greeting())}</p></div><span class="chip sample" id="sampleChip" hidden title="Placeholder content to show how each screen works">Sample content</span></div>
    <div id="homeBody">${skeleton()}</div></section>`;
  let played = false;

  function draw(h, news) {
    const n = attentionCount(h.attention), m = h.manager;
    $("#greet", host).textContent = `${greeting()} ${n ? `${n} ${n === 1 ? "thing needs" : "things need"} your attention.` : "Nothing needs your attention right now."}`;
    $("#sampleChip", host).hidden = !h.sample;
    $("#homeBody", host).innerHTML = `
      <div class="mgr">${avatar(S.manager, "")}<div class="grow"><b>${esc(fullName(S.manager))}</b> <span class="muted">${esc(person(S.manager)?.job_title || "")}</span>
          <span class="pill ps-${m.connected ? "active" : "offline"}">${m.connected ? "Online" : "Offline"}</span>
          <p class="small muted">${esc(m.note)}</p></div>
        <button class="btn quiet" type="button" data-profile="${esc(S.manager)}">Open Profile</button></div>
      <h2>Needs Your Attention</h2>
      <div class="attn" id="attn">${attentionHtml(h.attention)}</div>
      <h2>Announcement Board</h2>
      <div id="news">${announcementsHtml(news)}</div>
      <h2>Work at a Glance</h2>
      <div class="glance">${GLANCE.map(s => `<a class="tile st-${s}" href="#tasks"><b>${h.counts[s]}</b><span>${esc(STATUS[s])}</span></a>`).join("")}</div>
      <h2>Recent Activity</h2>
      <ul class="feed">${h.activity.map(a => `<li ${a.subject_type === "task" ? `class="click" data-task="${esc(a.subject_id)}" tabindex="0" role="button"` : ""}>
          ${person(a.actor_id) ? avatar(a.actor_id, "sm", false) : `<span class="av sm sys" aria-hidden="true">·</span>`}
          <span class="what">${esc(a.text)}</span><span class="when">${esc(ago(a.at))}</span></li>`).join("") || `<li class="empty">Nothing has happened yet.</li>`}</ul>`;
    bindAttention($("#attn", host), refresh);
    bindAnnouncements($("#news", host), refresh);
    if (!played) { played = true; enter($(".home", host)); }
    $$("li[data-task]", host).forEach(li => {
      li.onclick = () => openTask(Number(li.dataset.task), refresh);
      li.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); li.click(); } };
    });
  }

  async function refresh() {
    if (dead) return;
    try { const [h, news] = await Promise.all([api("/home"), api("/announcements?limit=5")]); draw(h, news.items); } catch (err) { $("#homeBody", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  }
  const tick = () => { timer = setTimeout(async () => {
    const typing = host.contains(document.activeElement) && /TEXTAREA|INPUT|SELECT/.test(document.activeElement.tagName);
    if (!typing) await refresh();
    if (!dead) tick();
  }, 8000); };

  await refresh();
  tick();
  return { destroy() { dead = true; clearTimeout(timer); } };
}
