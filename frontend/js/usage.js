import { api } from "./api.js";
import { S, avatar, can, loadPeople } from "./state.js";
import { $, $$, ago, enter, esc, skeleton, store, toast } from "./util.js";

const compact = new Intl.NumberFormat([], { notation: "compact", maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat();
const dayName = iso => new Date(iso + "T12:00:00").toLocaleDateString([], { month: "short", day: "numeric" });

/* Usage: which agent is using the most, and which model each agent runs on. The models offered are Claude's for now. */
export async function mount(host) {
  let days = Number(store.get("usageDays")) === 30 ? 30 : 7, dead = false, timer = null, models = [];
  host.innerHTML = `<section class="usage"><div class="th"><div><h1>Usage</h1><p class="lede">Which agent is using the most, and which model each one runs on.</p></div>
      <span class="chip sample" id="uSample" hidden title="Placeholder content to show how this screen works">Sample content</span></div>
    <div class="seg" role="group" aria-label="Period"><button type="button" data-days="7" aria-pressed="${days === 7}">7 Days</button><button type="button" data-days="30" aria-pressed="${days === 30}">30 Days</button></div>
    <div id="uBody">${skeleton()}</div></section>`;

  const options = a => {
    const claude = models.filter(m => m.selectable), has = claude.some(m => m.id === a.model_id);
    return `<optgroup label="Claude">${claude.map(m => `<option value="${esc(m.id)}" ${m.id === a.model_id ? "selected" : ""}>${esc(m.label)}</option>`).join("")}
      ${has || !a.model_id ? "" : `<option value="${esc(a.model_id)}" selected disabled>${esc(a.model_label || a.model_id)}</option>`}</optgroup>
      <optgroup label="Local models on the NAS"><option disabled>Not available yet</option></optgroup>`;
  };

  function draw(u) {
    const top = u.agents[0], max = Math.max(1, ...u.daily.map(d => d.tokens)), none = !u.totals.runs;
    $("#uSample", host).hidden = !u.sample;
    $("#uBody", host).innerHTML = `
      <div class="glance ugl"><div class="tile"><b>${compact.format(u.totals.tokens)}</b><span>Tokens in ${u.days} days</span></div>
        <div class="tile"><b>${whole.format(u.totals.runs)}</b><span>Runs</span></div>
        <div class="tile"><b class="small2">${none ? "None yet" : esc(top.name)}</b><span>Using the most</span></div></div>
      ${none ? `<div class="note locked">No usage yet. Nothing is connected to a model, so no agent has run. Each run an agent makes will be counted here.</div>` : ""}
      <h2>Tokens Per Day</h2>
      <div class="bars" role="img" aria-label="Tokens used each day over the last ${u.days} days, ${compact.format(u.totals.tokens)} in all">${u.daily.map((d, i) =>
        `<div class="bar" title="${esc(dayName(d.day))}: ${whole.format(d.tokens)} tokens"><i style="--h:${(100 * d.tokens / max).toFixed(1)}%;--i:${i}"></i>${u.days === 7 || i % 5 === 0 || i === u.daily.length - 1 ? `<span>${esc(dayName(d.day))}</span>` : ""}</div>`).join("")}</div>
      <h2>Agents, Heaviest First</h2>
      <ol class="urank">${u.agents.map((a, i) => `<li class="urow"><span class="ur">${i + 1}</span>
        <div class="uwho">${avatar(a.id, "lg")}<div><b>${esc(a.name)}</b><span class="muted small">${esc(a.job_title)}</span></div></div>
        <div class="umeter"><div class="ubar" role="img" aria-label="${a.share}% of all usage"><i style="--w:${a.share}%"></i></div>
          <span class="small muted">${a.runs ? `${whole.format(a.input)} read · ${whole.format(a.output)} written · ${whole.format(a.runs)} ${a.runs === 1 ? "run" : "runs"} · last ${esc(ago(a.last_at))}` : "No runs in this period"}</span></div>
        <div class="unum"><b>${compact.format(a.total)}</b><span class="muted small">${a.share}%</span></div>
        <label class="umodel"><span class="small muted">Model</span><select data-agent="${esc(a.id)}" ${can("intelligence") ? "" : "disabled"} aria-label="Model for ${esc(a.name)}">${options(a)}</select></label></li>`).join("")}</ol>
      <p class="muted small ufoot">Only Claude models can be chosen for now. Local models stored on the NAS server, reachable over the tailnet, will be added to this list when they are ready.</p>`;
    $$("[data-agent]", host).forEach(s => s.onchange = async () => {
      const id = s.dataset.agent;
      try {
        await api("/agents/models", { method: "PUT", body: { assignments: { [id]: s.value } } });
        toast(`${S.byId.get(id)?.name || id} now runs on ${s.selectedOptions[0].textContent}.`);
        await loadPeople();
        await refresh();
      } catch (err) { toast(err.message); await refresh(); }
    });
  }

  async function refresh() {
    if (dead) return;
    try { models = (await api("/models")).items; draw(await api(`/usage?days=${days}`)); }
    catch (err) { $("#uBody", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  }
  $$("[data-days]", host).forEach(b => b.onclick = () => {
    days = Number(b.dataset.days); store.set("usageDays", String(days));
    $$("[data-days]", host).forEach(x => x.setAttribute("aria-pressed", String(x === b)));
    enter($(".usage", host));
    refresh();
  });
  const tick = () => { timer = setTimeout(async () => { if (!host.contains(document.activeElement) || document.activeElement.tagName !== "SELECT") await refresh(); if (!dead) tick(); }, 15000); };

  enter($(".usage", host));
  await refresh();
  tick();
  return { destroy() { dead = true; clearTimeout(timer); } };
}
