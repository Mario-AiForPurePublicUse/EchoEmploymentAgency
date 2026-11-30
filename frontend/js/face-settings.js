import { api } from "./api.js";
import { loadPeople } from "./state.js";
import { $, $$, ago, esc, toast } from "./util.js";
import { faceOf, faceSlot, loadError, mountSlots, releaseSlots } from "./face.js";

/*
 * Visual Appearance: the part of an employee's settings that is about their face. It sits in the employee's card in Administration.
 *
 * What a person can do here, and what they cannot:
 *   see the face, try each expression on it, and change how it is shown (provider, video, quality, reduced motion, material, automatic resource allocation),
 *   check that the stored face is whole and have a damaged still redrawn,
 *   approve a proposed face, and ask for a new one.
 * Nothing on this screen makes a new face on its own. A new face is a request that a person approves in Approvals, and only then can it be made; the old one stays in the history.
 */
const EXPRESSIONS = [
  ["idle", "Idle", {}], ["listening", "Listening", { voice: "listening" }], ["speaking", "Speaking", { voice: "speaking" }], ["thinking", "Thinking", { text: "composing" }], ["working", "Working", { exec: "working" }],
  ["waiting", "Waiting", { exec: "waiting" }], ["approval", "Awaiting Approval", { exec: "approval" }], ["muted", "Muted", { voice: "muted" }], ["interrupted", "Interrupted", { voice: "interrupted" }],
  ["offline", "Offline", { presence: "offline" }], ["positive", "Positive Acknowledgment", { positive: true }], ["problem", "Reporting a Problem", { exec: "problem" }],
];
const QUIET = { presence: "online", voice: "idle", text: "idle", exec: "idle", positive: false };
const LABELS = { provider: "Provider", video: "Video", quality: "Quality", reduced_motion: "Reduced motion", material: "Material" };
const CHOICES = {
  video: [["auto", "Automatic"], ["on", "On"], ["off", "Off"]],
  quality: [["automatic", "Automatic"], ["standard", "Standard"], ["enhanced", "Enhanced"], ["power-efficient", "Power Efficient"], ["static", "Static"]],
  reduced_motion: [["system", "Follow this computer"], ["on", "On"], ["off", "Off"]],
  material: [["flat", "Flat"], ["glass", "Glass"], ["fluffy", "Fluffy"]],
};
const HELP = {
  video: "Whether this employee's face moves for people who look at it. Off shows the still portrait and draws nothing.",
  quality: "Automatic follows how well the viewer's computer is keeping up. Static never animates. Power Efficient moves only while the employee speaks.",
  reduced_motion: "Reduced motion keeps the face still and shows what it is doing with its eyes and a small mark.",
  material: "Flat is the default and the lightest. Glass and fluffy use the viewer's graphics chip (WebGL 2) and fall back to flat without it.",
};

export const appearanceMarkup = () => `<div id="meFace" class="vis"><p class="muted small">Loading…</p></div>`;

export async function mountAppearance(root, pid, { onChange = () => {} } = {}) {
  let state = null, edits = {}, expression = "idle";
  const read = async () => {
    const [identity, providers, replacement, history] = await Promise.all([api(`/face/identities/${pid}`), api("/face/providers"), api(`/face/identities/${pid}/replacement`), api(`/face/identities/${pid}/history`)]);
    state = { identity, providers, replacement, history: history.items };
    edits = { ...identity.preferences, material: identity.material };
  };
  const identityOf = () => ({ ...state.identity, material: edits.material, preferences: edits });

  async function draw() {
    releaseSlots(root);
    const { identity: i, providers, replacement, history } = state, proposed = i.status === "proposed";
    root.innerHTML = `
      <div class="vis-row">
        <div class="vis-preview">${faceSlot(pid, 132, "preview")}<span class="muted small">Preview</span></div>
        <div class="vis-meta">
          <p><b>${esc(i.color_name)} ${esc(i.definition.name)}</b> <span class="pill ${proposed ? "st-waiting" : "st-completed"}">${proposed ? "Proposed" : "Approved"}</span> <span class="muted small">revision ${i.revision} · made by Face Engine ${esc(i.face_engine)}</span></p>
          <p class="small muted">${proposed ? "This face was made for an employee Echo already knew. Their current picture is still the one everyone sees until you approve it." : `Approved by ${esc(i.approved_by || "the system")} ${i.approved_at ? esc(ago(i.approved_at)) : ""}. It is the same face in calls, chats and the organization chart, and it stays the same when the model, voice or computer changes.`}</p>
          ${proposed ? `<div class="acts"><button class="btn" type="button" data-act="approve">Approve This Face</button></div>` : ""}
        </div>
      </div>
      <div class="vis-expr" role="group" aria-label="Try an expression">${EXPRESSIONS.map(([k, l]) => `<button class="chip ${k === expression ? "on" : ""}" type="button" data-expr="${k}" aria-pressed="${k === expression}">${esc(l)}</button>`).join("")}</div>
      <p class="muted small">Expressions are tried on the preview only. A speaking preview moves to a made-up rhythm, not to real speech.</p>
      <div class="vis-form">
        <label>Provider<select data-pref="provider">${providers.providers.map(p => `<option value="${esc(p.id)}" ${p.available ? "" : "disabled"} ${edits.provider === p.id ? "selected" : ""}>${esc(p.label)}${p.available ? "" : " (not available)"}</option>`).join("")}</select></label>
        <p class="muted small" id="vProvider">${esc(providers.providers.find(p => p.id === edits.provider)?.detail || "")}</p>
        ${Object.keys(CHOICES).map(k => `<label>${LABELS[k]}<select data-pref="${k}">${CHOICES[k].map(([v, l]) => `<option value="${v}" ${edits[k] === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label><p class="muted small">${esc(HELP[k])}</p>`).join("")}
        <label class="check"><input type="checkbox" data-pref="auto_resource" ${edits.auto_resource ? "checked" : ""}> Allow automatic resource allocation <span class="muted small">Lower the quality for this face when the viewer's computer is busy, and raise it again when it is not.</span></label>
        <p class="muted small">${esc(providers.providers.find(p => p.id === "audio2face").detail)}</p>
      </div>
      <div class="acts"><button class="btn" type="button" data-act="save">Save Appearance</button><button class="btn quiet" type="button" data-act="verify">Check Integrity</button>
        ${replacement.approved ? `<button class="btn" type="button" data-act="make" data-approval="${replacement.approved.id}">Make the New Face</button>` : replacement.pending ? `<span class="muted small">A new face was requested and is waiting in Approvals.</span>` : `<input id="vReason" type="text" maxlength="300" placeholder="Why should this face change?" aria-label="Why should this face change?"><button class="btn quiet" type="button" data-act="ask">Request a New Face</button>`}</div>
      <p class="small" id="vResult" role="status"></p>
      <details class="vis-hist"><summary>History of this face (${history.length})</summary><ul class="plain">${history.map(h => `<li>${esc(h.event.replace("_", " "))} · revision ${h.revision} <span class="muted">by ${esc(h.actor)}, ${esc(ago(h.at))}. ${esc(h.detail)}</span></li>`).join("")}</ul></details>`;
    bind();
    mountPreview();
  }

  function mountPreview() {
    mountSlots(root, () => ({ ...QUIET }), () => identityOf()).then(() => {
      const face = faceOf($("[data-face-slot]", root));
      if (face) { face.update({ onPreviewEnd: () => { $("#vResult", root).textContent = "The preview stopped moving after two minutes, to save power. Choose an expression to start it again."; } }); trial(face); }
    }).catch(err => { $("#vResult", root).textContent = loadError() || err.message; });
  }
  function trial(face) {
    face.touch();
    const [, , channels] = EXPRESSIONS.find(e => e[0] === expression);
    face.levelFrom(expression === "speaking" ? () => 0.5 + 0.4 * Math.sin(performance.now() / 110) : () => 0);
    face.set({ ...QUIET, ...channels });
  }

  function bind() {
    $$("[data-expr]", root).forEach(b => b.onclick = () => { expression = b.dataset.expr; $$("[data-expr]", root).forEach(x => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", String(x === b)); }); const f = faceOf($("[data-face-slot]", root)); if (f) trial(f); });
    $$("[data-pref]", root).forEach(c => c.onchange = () => {
      const k = c.dataset.pref;
      edits[k] = c.type === "checkbox" ? c.checked : c.value;
      if (k === "provider") $("#vProvider", root).textContent = state.providers.providers.find(p => p.id === c.value)?.detail || "";
      const f = faceOf($("[data-face-slot]", root));
      f?.update({ identity: identityOf(), prefs: { ...edits } });                // the preview follows the choice before it is saved
      f?.touch();
    });
    $$("[data-act]", root).forEach(b => b.onclick = () => act(b.dataset.act, b));
  }

  async function act(what, button) {
    const result = $("#vResult", root);
    button.disabled = true;
    try {
      if (what === "save") {
        const { material, ...prefs } = edits;
        await api(`/face/identities/${pid}/preferences`, { method: "PUT", body: prefs });
        if (material !== state.identity.material) await api(`/face/identities/${pid}/material`, { method: "POST", body: { material } });
        toast("Appearance saved. The face is the same one."); await refresh();
      } else if (what === "approve") {
        await api(`/face/identities/${pid}/approve`, { method: "POST" });
        toast("Face approved. It now shows everywhere this employee appears."); await refresh();
      } else if (what === "verify") {
        const r = await api(`/face/identities/${pid}/verify`);
        if (r.ok) result.textContent = "The stored face is whole: its definition, colours, still and fingerprint all agree.";
        else {
          result.textContent = `Problems: ${r.problems.join("; ")}. `;
          const fix = document.createElement("button");
          fix.className = "btn quiet"; fix.type = "button"; fix.textContent = "Repair";
          fix.onclick = async () => { try { const out = await api(`/face/identities/${pid}/repair`, { method: "POST" }); toast(out.repaired ? `Repaired (${out.how}). It is the same face.` : out.problems.join("; ")); await refresh(); } catch (err) { toast(err.message); } };
          result.append(fix);
        }
      } else if (what === "ask") {
        const reason = $("#vReason", root).value.trim();
        if (!reason) { result.textContent = "Say why the face should change. The reason is kept with the request."; button.disabled = false; return; }
        await api(`/face/identities/${pid}/replacement`, { method: "POST", body: { reason } });
        toast("Requested. A person approves it in Approvals; the face does not change until then."); await refresh();
      } else if (what === "make") {
        await api(`/face/identities/${pid}/replace`, { method: "POST", body: { approval_id: Number(button.dataset.approval) } });
        toast("The new face was made. The old one is kept in the history."); await refresh();
      }
    } catch (err) { toast(err.message); }
    button.disabled = false;
  }

  async function refresh() { await read(); await loadPeople(); await draw(); onChange(); }
  await read();
  await draw();
}
