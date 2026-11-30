import { api } from "./api.js";
import { S, avatar, can, person } from "./state.js";
import { $, esc } from "./util.js";
import { openWizard } from "./onboard.js";
import { openProfile } from "./profile.js";
import { bindExternal, externalHtml } from "./external.js";

/* One box on the chart. It opens that person's profile. */
const node = p => `<button class="node" type="button" data-profile="${esc(p.id)}" aria-label="Open ${esc(p.name)}'s profile">
  ${avatar(p.id, "lg", false)}<span class="who"><b>${esc(p.name)}</b><span>${esc(p.job_title)}</span></span>
  <span class="chips"><span class="pill">${esc(p.rank)}</span><span class="pill">${esc(p.employee_type)}</span><span class="pill ps-${esc(p.status)}">${esc(p.status_label)}</span>${p.kind === "agent" && p.lifecycle && p.lifecycle !== "active" ? `<span class="pill st-todo" title="The owner's decision about this employee">${esc(S.vocab.lifecycle?.[p.lifecycle] || p.lifecycle)}</span>` : ""}</span></button>`;

/* The chart from the top down. Whoever reports to someone sits under them, so it grows by itself as people are added. */
const tree = nodes => nodes.length ? `<ul>${nodes.map(n => `<li>${node(person(n.id))}${tree(n.reports)}</li>`).join("")}</ul>` : "";

export async function mount(host) {
  const { roots } = await api("/org");
  host.innerHTML = `<section class="org"><div class="th"><h1>Organization</h1>${can("organization") ? `<button class="btn" id="addAgent" type="button">New Employee</button>` : ""}</div>
    <p class="lede">Who is here and who reports to whom. Click a picture or a name to open a profile.</p>
    <div class="chart tree" role="group" aria-label="Organization chart">${tree(roots)}</div>
    <div id="external"></div>
    <p class="note locked">${can("organization") ? "New Employee walks through identity, role, model, instructions, tools, voice and limits, and saves a Draft that cannot do anything. Qualification, approval and activation are separate steps in Administration." : "Only the administrator can add agents."}</p></section>`;
  const loadExternal = async () => {
    try { $("#external", host).innerHTML = await externalHtml(); bindExternal($("#external", host), loadExternal); } catch (err) { $("#external", host).innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
  };
  loadExternal();
  const add = $("#addAgent", host);
  if (add) add.onclick = () => openWizard(p => openProfile(p.id));
  return { destroy() {} };
}
