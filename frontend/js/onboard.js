import { api } from "./api.js";
import { S, loadPeople, person } from "./state.js";
import { $, $$, esc, toast, notifyChange } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";

/*
 * The employee wizard. Seven pages, and the last one saves a Draft. A draft is only a record: it cannot send messages, join calls, take work or call a model.
 * Qualification, approval and activation happen afterwards, in Administration, one explicit step each, and activation is switched off in this release.
 */
const PAGES = ["Identity", "Role", "Intelligence", "Instructions", "Tools and knowledge", "Voice and limits", "Review"];

export async function openWizard(done = () => {}) {
  const meta = await api("/employees");
  const resources = await api("/registry/resources");
  const people = S.people.filter(p => p.origin !== "external");
  const models = (await api("/models")).items.filter(m => m.selectable);
  const v = { name: "", job_title: "", department: "", rank: "Agent", reports_to: S.manager, responsibilities: "", personality: "", communication: "", aliases: "", provider: "", model_id: "", resources: [], privacy: "any",
              instructions: "", owner_preferences: "", tools: ["send_message", "read_knowledge", "write_knowledge", "manage_tasks"], knowledge_scopes: ["shared"], can_delegate: false,
              voice_provider: "browser", voice_language: "en-US", voice_speed: "1", voice_tone: "neutral", daily_token_limit: "", monthly_spend_cents: "", qualification: Object.keys(meta.qualification_tests) };
  let page = 0;

  const card = openDialog(`<div id="wz"></div>`, { label: "New Employee" });
  card.classList.add("wide");
  const take = () => {                                           // read the visible page into v before moving
    const g = id => $(`#w-${id}`, card);
    const read = (id, key = id) => { const el = g(id); if (el) v[key] = el.type === "checkbox" ? el.checked : el.value; };
    ["name", "job_title", "department", "rank", "reports_to", "responsibilities", "personality", "communication", "aliases", "provider", "model_id", "privacy", "instructions", "owner_preferences",
     "voice_provider", "voice_language", "voice_speed", "voice_tone", "daily_token_limit", "monthly_spend_cents", "can_delegate"].forEach(k => read(k));
    for (const [id, key] of [["resources", "resources"], ["tools", "tools"], ["scopes", "knowledge_scopes"], ["qual", "qualification"]]) {
      const box = g(id); if (box) v[key] = [...box.querySelectorAll("input:checked")].map(i => i.value);
    }
  };
  const lines = t => String(t).split("\n").map(x => x.trim()).filter(Boolean);
  const checks = (id, options, chosen) => `<span class="checks" id="w-${id}">${options.map(([k, l, tip]) => `<label class="chk" ${tip ? `title="${esc(tip)}"` : ""}><input type="checkbox" value="${esc(k)}" ${chosen.includes(k) ? "checked" : ""}> ${esc(l)}</label>`).join("")}</span>`;
  const field = (id, label, control, hint = "") => `<div class="field"><label for="w-${id}">${esc(label)}</label>${control}${hint ? `<span class="hint">${esc(hint)}</span>` : ""}</div>`;
  const input = (id, val, extra = "") => `<input id="w-${id}" value="${esc(val)}" ${extra}>`;
  const select = (id, opts, val) => `<select id="w-${id}">${opts.map(([k, l]) => `<option value="${esc(k)}" ${String(k) === String(val) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;

  const body = () => {
    if (page === 0) return field("name", "Name", input("name", v.name, 'maxlength="80" required'), "Spoken names and @mentions use this. Aliases are below.") + field("aliases", "Other names or titles people may use (one per line)", `<textarea id="w-aliases" rows="2">${esc(v.aliases)}</textarea>`, "An alias that matches someone else is refused, so people are never mixed up.")
      + `<p class="note">The employee gets a permanent identifier. It stays the same when the model, voice or computer changes. A profile picture can be added on their profile after saving.</p>`;
    if (page === 1) return field("job_title", "Job title", input("job_title", v.job_title, 'maxlength="80" required')) + field("department", "Department", input("department", v.department, 'maxlength="80"'))
      + field("rank", "Level in the organization", select("rank", S.vocab.ranks.filter(r => r !== "Owner").map(r => [r, r]), v.rank), "Where they sit. It grants no tool or permission.")
      + field("reports_to", "Reports to", select("reports_to", people.map(p => [p.id, `${p.name} (${p.job_title})`]), v.reports_to))
      + field("responsibilities", "Responsibilities (one per line)", `<textarea id="w-responsibilities" rows="5">${esc(v.responsibilities)}</textarea>`);
    if (page === 2) return field("provider", "Intelligence provider", select("provider", [["", "Choose later"], ...Object.entries(meta.providers)], v.provider), "Only the deterministic test provider is connected. Others are recorded for later.")
      + field("model_id", "Model", select("model_id", [["", "Choose later"], ...models.map(m => [m.id, `${m.label}${m.provider ? " · " + m.provider : ""}`])], v.model_id), "Local models appear here once the model registry has approved them.")
      + field("resources", "Computing resources it may use", resources.items.length ? checks("resources", resources.items.map(r => [r.id, `${r.name} (${r.status})`]), v.resources) : `<span class="muted">No computing resources are registered yet (Administration, Computing).</span>`)
      + field("privacy", "Privacy", select("privacy", [["any", "May use any approved resource"], ["local_only", "Local resources only. Never a remote or paid service."]], v.privacy));
    if (page === 3) return field("personality", "Personality and communication style", `<textarea id="w-personality" rows="3">${esc(v.personality)}</textarea>`) + field("communication", "Communication preferences", input("communication", v.communication, 'placeholder="Short answers, plain words"'))
      + field("owner_preferences", "Owner preferences it must follow (one per line)", `<textarea id="w-owner_preferences" rows="3">${esc(v.owner_preferences)}</textarea>`)
      + field("instructions", "Operating instructions (Markdown)", `<textarea id="w-instructions" rows="6">${esc(v.instructions)}</textarea>`, "Readable instructions. Platform policy is added by Echo and cannot be written or removed here.");
    if (page === 4) return field("tools", "Approved tools", checks("tools", Object.entries(meta.tools).map(([k, l]) => [k, k.replace(/_/g, " "), l]), v.tools), "Anything not ticked is refused by Echo's code, whatever a prompt says.")
      + `<p class="muted small">Never grantable to an agent: ${Object.keys(meta.never).map(k => k.replace(/_/g, " ")).join(", ")}. Only a person does those.</p>`
      + field("scopes", "Shared knowledge it may read", checks("scopes", [["shared", "Company knowledge"], ...S.products.map(p => [`product:${p.id}`, `${p.name} product knowledge`])], v.knowledge_scopes), "Its own private memory is always its own. Nobody else's is readable.")
      + `<label class="field row"><input id="w-can_delegate" type="checkbox" ${v.can_delegate ? "checked" : ""}> May delegate work to others (needs the delegate tool too)</label>`;
    if (page === 5) return `<div class="two">${field("voice_provider", "Voice", select("voice_provider", Object.entries(S.vocab.voice_providers), v.voice_provider))}${field("voice_language", "Language", input("voice_language", v.voice_language))}</div>
      <div class="two">${field("voice_speed", "Speaking speed", input("voice_speed", v.voice_speed, 'type="number" step="0.1" min="0.5" max="2"'))}${field("voice_tone", "Tone", select("voice_tone", Object.entries(S.vocab.voice_tones), v.voice_tone))}</div>
      <div class="two">${field("daily_token_limit", "Daily token limit", input("daily_token_limit", v.daily_token_limit, 'type="number" min="0" placeholder="No limit"'), "Enforced when work is queued.")}${field("monthly_spend_cents", "Monthly spending limit (cents)", input("monthly_spend_cents", v.monthly_spend_cents, 'type="number" min="0" placeholder="No limit"'), "Recorded. Spending is not tracked yet, so it cannot be enforced.")}</div>`
      + field("qual", "Qualification tests required before approval", checks("qual", Object.entries(meta.qualification_tests).map(([k, l]) => [k, k.replace(/_/g, " "), l]), v.qualification));
    const boss = person(v.reports_to);
    return `<dl class="facts wide"><dt>Name</dt><dd>${esc(v.name) || "—"}</dd><dt>Title</dt><dd>${esc(v.job_title) || "—"} · ${esc(v.rank)}${v.department ? " · " + esc(v.department) : ""}</dd><dt>Reports to</dt><dd>${esc(boss?.name || v.reports_to)}</dd>
      <dt>Provider · model</dt><dd>${esc(v.provider || "later")} · ${esc(v.model_id || "later")}</dd><dt>Tools</dt><dd>${v.tools.length ? esc(v.tools.join(", ")) : "none"}</dd><dt>Knowledge</dt><dd>${esc(v.knowledge_scopes.join(", ") || "none")}</dd>
      <dt>Resources</dt><dd>${esc(v.resources.join(", ") || "none yet")}${v.privacy === "local_only" ? " · local only" : ""}</dd><dt>Qualification</dt><dd>${esc(v.qualification.join(", ").replace(/_/g, " ")) || "none required"}</dd></dl>
      <p class="note locked"><b>This saves a Draft.</b> A draft cannot send messages, join calls, claim work or use a model. After saving you record its qualification, approve it, and only then can it be activated. Activation is switched off in this release because no model is connected.</p>`;
  };

  const draw = () => {
    $("#wz", card).innerHTML = `<div class="top"><div><h2>New Employee</h2><div class="sub">Step ${page + 1} of ${PAGES.length}: ${esc(PAGES[page])}</div></div><button class="x" type="button" id="wzX" aria-label="Close">×</button></div>
      <ol class="stages" aria-label="Steps">${PAGES.map((t, i) => `<li class="${i < page ? "done" : i === page ? "now" : ""}" ${i === page ? 'aria-current="step"' : ""}>${esc(t)}</li>`).join("")}</ol>
      <form id="wzForm" novalidate>${body()}<p class="formerr" id="wzErr" role="alert" hidden></p>
      <div class="acts">${page > 0 ? `<button class="btn quiet" type="button" id="wzBack">Back</button>` : ""}<button class="btn" type="submit">${page === PAGES.length - 1 ? "Save as Draft" : "Next"}</button><button class="btn quiet" type="button" id="wzNo">Cancel</button></div></form>`;
    $("#wzX", card).onclick = $("#wzNo", card).onclick = closeDialog;
    const back = $("#wzBack", card); if (back) back.onclick = () => { take(); page--; draw(); };
    $("#wzForm", card).onsubmit = async e => {
      e.preventDefault();
      take();
      const err = $("#wzErr", card);
      err.hidden = true;
      if (page === 0 && !v.name.trim()) { err.textContent = "Give the employee a name."; err.hidden = false; return; }
      if (page === 1 && (!v.job_title.trim() || !lines(v.responsibilities).length)) { err.textContent = "A job title and at least one responsibility are needed."; err.hidden = false; return; }
      if (page < PAGES.length - 1) { page++; draw(); return; }
      try {
        const body = { name: v.name, aliases: lines(v.aliases), job_title: v.job_title, department: v.department, rank: v.rank, reports_to: v.reports_to, responsibilities: lines(v.responsibilities), personality: v.personality,
          communication: v.communication ? { notes: v.communication } : {}, provider: v.provider, model_id: v.model_id || undefined, resources: v.resources, privacy: v.privacy, tools: v.tools, knowledge_scopes: v.knowledge_scopes,
          can_delegate: !!v.can_delegate, daily_token_limit: v.daily_token_limit === "" ? null : Number(v.daily_token_limit), monthly_spend_cents: v.monthly_spend_cents === "" ? null : Number(v.monthly_spend_cents),
          voice: { provider: v.voice_provider, language: v.voice_language, speed: Number(v.voice_speed) || 1, tone: v.voice_tone }, qualification_required: v.qualification, instructions: v.instructions };
        const prefs = lines(v.owner_preferences);
        const made = await api("/employees", { method: "POST", body });
        if (prefs.length) { const h = await api(`/employees/${made.id}/harness`); await api(`/employees/${made.id}/harness`, { method: "PUT", body: { config: { ...h.current.config, owner_preferences: prefs }, instructions: v.instructions } }); }
        closeDialog();
        toast(`${made.name} was saved as a Draft. Open Administration to qualify and approve.`, 7000);
        notifyChange();
        await loadPeople();                                           // the new employee must be in the people list before any screen draws the chart
        window.dispatchEvent(new Event("echo:people-changed"));
        done(made);
      } catch (e2) { err.textContent = e2.message; err.hidden = false; }
    };
  };
  draw();
}
