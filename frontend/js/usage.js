import { api } from "./api.js";
import { avatar, loadPeople } from "./state.js";
import { $, $$, compact, esc, nfmt, skeleton, store, toast } from "./util.js";

const dayName = (iso, short) => new Date(iso + "T12:00:00").toLocaleDateString([], short ? { month: "numeric", day: "numeric" } : { weekday: "short", month: "short", day: "numeric" });

/* A bar chart as inline SVG. Each bar has a title, so hovering shows its value. */
function barChart(rows, key, title, fmt, label) {
  const W = 520, H = 150, L = 6, B = 20, T = 8, n = rows.length, ph = H - B - T;
  const max = Math.max(...rows.map(r => Number(r[key]) || 0), 0);
  const slot = (W - L * 2) / n, bw = Math.max(4, slot - Math.max(2, slot * 0.28));
  const bars = rows.map((r, i) => {
    const v = Number(r[key]) || 0, h = max ? Math.max(v ? 2 : 0, ph * v / max) : 0;
    const x = L + i * slot + (slot - bw) / 2, y = T + ph - h;
    const show = n <= 8 || i === 0 || i === n - 1 || i === Math.floor(n / 2);
    return `<g><title>${esc(label(r))}: ${esc(fmt(v))}</title><rect class="hit" x="${L + i * slot}" y="${T}" width="${slot}" height="${ph}"/>
      <rect class="bar${v ? "" : " zero"}" x="${x}" y="${v ? y : T + ph - 1}" width="${bw}" height="${v ? h : 1}" rx="3"/>
      ${show ? `<text x="${x + bw / 2}" y="${H - 5}" text-anchor="middle">${esc(label(r, true))}</text>` : ""}</g>`;
  }).join("");
  return `<div class="chart"><h3>${esc(title)} <span class="muted">· highest ${esc(fmt(max))}</span></h3>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}"><line class="ax" x1="${L}" x2="${W - L}" y1="${T + ph}" y2="${T + ph}"/>${bars}</svg></div>`;
}

export async function mount(host) {
  const U = { data: null, pending: {}, range: store.get("usageRange", "daily"), timer: null, dead: false };

  async function load(quiet = false) {
    const d = await api("/usage");
    if (U.dead) return;
    U.data = d;
    const top = $(".usage", host)?.scrollTop || 0;
    draw();
    if (quiet && $(".usage", host)) $(".usage", host).scrollTop = top;
  }

  function draw() {
    const d = U.data, t = d.totals, dirty = Object.keys(U.pending).length;
    const R = U.range === "daily" ? d.daily : d.weekly;
    const label = U.range === "daily" ? (r, short) => dayName(r.day, short) : (r, short) => (short ? "" : "Week of ") + dayName(r.week_of, true);
    const modelOptions = cur => d.models.map(m => `<option value="${esc(m.id)}" ${m.id === cur ? "selected" : ""}>${esc(m.label)} · ${esc(m.id)}</option>`).join("");

    host.innerHTML = `<section class="usage">
      <div class="th"><h1>Usage</h1>${d.sample ? `<span class="chip sample" title="These runs are placeholders until the agents are connected">Sample data</span>` : ""}</div>
      <p class="lede">Which model each agent runs on, and what they have used. Tokens are what each run reports.</p>

      <div class="utiles">
        <div class="utile"><b>${nfmt(t.runs)}</b><span>Agent Runs</span></div>
        <div class="utile"><b>${compact(t.input_tokens)} in · ${compact(t.output_tokens)} out</b><span>Tokens</span></div>
        <div class="utile"><b>${nfmt(t.runs_14d)}</b><span>Runs in the Last 14 Days</span></div>
        <div class="utile"><b>${d.agents.length}</b><span>Agents</span></div>
      </div>

      <section class="ucard"><h2>By Agent</h2>
        <p class="sub">The exact model each agent runs on. Change a model, then save.</p>
        <div class="uwrap"><table class="utable"><thead><tr><th>Agent</th><th>Model</th><th class="num">Runs</th><th class="num">Tokens In / Out</th></tr></thead><tbody>
        ${d.agents.map(a => { const cur = U.pending[a.id] || a.model_id;
          return `<tr><td><div class="who">${avatar(a.id, "sm")}<div>${esc(a.name)}<small>${esc(a.title)}</small></div></div></td>
            <td><select data-model="${esc(a.id)}" aria-label="Model for ${esc(a.name)}" class="${cur !== a.model_id ? "changed" : ""}">${modelOptions(cur)}</select></td>
            <td class="num">${nfmt(a.runs)}</td><td class="num">${a.runs ? `${compact(a.input_tokens)} / ${compact(a.output_tokens)}` : "–"}</td></tr>`; }).join("")}
        </tbody></table></div>
        <div class="ubar"><button class="btn" id="uSave" type="button" ${dirty ? "" : "disabled"}>Save Models</button>
          <button class="btn quiet" id="uUndo" type="button" ${dirty ? "" : "disabled"}>Undo</button>${dirty ? `<span class="small muted">${dirty} unsaved ${dirty === 1 ? "change" : "changes"}</span>` : ""}</div>
      </section>

      <section class="ucard"><h2>Models</h2>
        <p class="sub">The models an agent can be given. Use the exact identifier the provider gives, such as <code>claude-opus-5-5</code> or <code>gemma3:27b</code>.</p>
        <ul class="mlist">${d.models.map(m => `<li><div><b>${esc(m.label)}</b><code class="mid">${esc(m.id)}</code>${m.provider ? `<span class="muted small">${esc(m.provider)}</span>` : ""}</div>
          <span class="small muted">${m.agents ? `Used by ${m.agents} ${m.agents === 1 ? "agent" : "agents"}` : "Not in use"}</span>
          <button class="btn quiet" type="button" data-rmmodel="${esc(m.id)}" ${m.agents ? "disabled" : ""} title="${m.agents ? "Give its agents another model first" : "Remove from the list"}" aria-label="Remove ${esc(m.label)}">Remove</button></li>`).join("")}</ul>
        <form class="addm" id="mForm"><label>Model Identifier<input id="mId" maxlength="120" required placeholder="claude-opus-5-5"></label>
          <label>Name<input id="mLabel" maxlength="80" placeholder="Optional"></label>
          <label>Provider<input id="mProv" maxlength="60" placeholder="Optional"></label><button class="btn quiet" type="submit">Add Model</button></form>
      </section>

      <section class="ucard"><h2>History</h2>
        <div class="seg" role="group" aria-label="Range"><button type="button" data-range="daily" aria-pressed="${U.range === "daily"}">Last 14 Days</button>
          <button type="button" data-range="weekly" aria-pressed="${U.range === "weekly"}">Last 8 Weeks</button></div>
        <div class="charts">${barChart(R, "runs", "Agent Runs", v => nfmt(v) + (v === 1 ? " run" : " runs"), label)}${barChart(R, "tokens", "Tokens", v => compact(v) + " tokens", label)}</div>
      </section></section>`;
    bind();
  }

  function bind() {
    $$("[data-model]", host).forEach(s => s.onchange = () => {
      const a = U.data.agents.find(x => x.id === s.dataset.model);
      if (s.value === a.model_id) delete U.pending[a.id]; else U.pending[a.id] = s.value;
      draw();
      $(`[data-model="${a.id}"]`, host)?.focus();
    });
    $("#uUndo", host).onclick = () => { U.pending = {}; draw(); };
    $("#uSave", host).onclick = async () => {
      try {
        await api("/agents/models", { method: "PUT", body: { assignments: U.pending } });
        toast("Models saved.");
        U.pending = {};
        await loadPeople();
        await load();
      } catch (err) { toast(err.message); }
    };
    $$("[data-range]", host).forEach(b => b.onclick = () => { U.range = b.dataset.range; store.set("usageRange", U.range); draw(); });
    $$("[data-rmmodel]", host).forEach(b => b.onclick = async () => {
      try { await api(`/models/${encodeURIComponent(b.dataset.rmmodel).replace(/%2F/g, "/")}`, { method: "DELETE" }); toast("Removed from the list."); await load(true); }
      catch (err) { toast(err.message); }
    });
    $("#mForm", host).onsubmit = async e => {
      e.preventDefault();
      try {
        await api("/models", { method: "POST", body: { id: $("#mId", host).value, label: $("#mLabel", host).value, provider: $("#mProv", host).value } });
        toast("Added to the list.");
        await load(true);
      } catch (err) { toast(err.message); }
    };
  }

  host.innerHTML = `<section class="usage"><h1>Usage</h1>${skeleton()}</section>`;
  await load();
  /* refresh now and then, but never while a change is half made */
  const tick = () => { U.timer = setTimeout(async () => {
    const editing = Object.keys(U.pending).length || host.contains(document.activeElement) && /SELECT|INPUT/.test(document.activeElement.tagName);
    if (!editing) { try { await load(true); } catch (_) { /* next time */ } }
    if (!U.dead) tick();
  }, 15000); };
  tick();

  return { destroy() { U.dead = true; clearTimeout(U.timer); } };
}
