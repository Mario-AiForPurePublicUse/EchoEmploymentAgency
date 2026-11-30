import { api } from "./api.js";
import { $, $$, esc, skeleton, store } from "./util.js";

const when = iso => new Date(iso + "T12:00:00").toLocaleDateString([], { month: "long", day: "numeric", year: "numeric" });

/* The update log: every version, newest first. Each is a collapsible entry, and the newest starts open. */
export async function mount(host) {
  host.innerHTML = `<section class="updates"><div class="th"><div><h1>Update Log</h1><p class="lede" id="uLede">${skeleton()}</p></div>
      <div class="acts nomargin"><button class="btn quiet" id="uOpen" type="button">Expand All</button><button class="btn quiet" id="uShut" type="button">Collapse All</button></div></div>
    <p class="muted small">Every change gets a version. <b>Major</b> (4.0.0): a major improvement. <b>Minor</b> (3.1.0): a feature or a small improvement. <b>Patch</b> (3.0.1): a fix.</p>
    <div id="uList"></div></section>`;
  let log;
  try { log = await api("/changelog"); } catch (err) { $("#uList", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; return { destroy() {} }; }
  let build = "";
  try { const v = await api("/version"); build = ` Build ${v.build}, database version ${v.schema_version}, API compatibility ${v.api_compat}.`; } catch (_) { /* the version is still shown */ }
  $("#uLede", host).textContent = `You are on version ${log.version}.${build} This is Echo's own history. Each product's releases are in its own tab.`;
  $("#uList", host).innerHTML = log.entries.map((e, i) => {
    const saved = store.get("update." + e.version), open = saved === null ? i === 0 : saved === "1";
    return `<details class="rel" id="u-${esc(e.version)}" ${open ? "open" : ""}><summary><span class="ver">v${esc(e.version)}</span><span class="rt">${esc(e.title)}</span>
        <span class="muted small rd">${esc(when(e.date))}${i === 0 ? " · Current" : ""}</span></summary>
      <div class="relbody"><ul>${e.items.map(t => `<li>${esc(t)}</li>`).join("")}</ul></div></details>`;
  }).join("");
  const all = open => $$(".rel", host).forEach(d => { d.open = open; });
  $("#uOpen", host).onclick = () => all(true);
  $("#uShut", host).onclick = () => all(false);
  host.addEventListener("toggle", e => { if (e.target.matches?.(".rel")) store.set("update." + e.target.id.slice(2), e.target.open ? "1" : "0"); }, true);
  return { destroy() {} };
}
