import { $, esc } from "./util.js";
import { closeDialog, openDialog } from "./dialog.js";

/* A small form in a dialog. fields: [{ name, label, type: text | textarea | select | number | checkbox | checks, options: [[value, label]], value, hint, required, rows }].
   Resolves with an object of the values, or null when it is cancelled. Used by every screen that asks for a few facts, so they all look and behave the same. */
export function ask(title, fields, { ok = "Save", sub = "" } = {}) {
  return new Promise(resolve => {
    const control = f => {
      const id = `f-${f.name}`, v = f.value ?? "";
      if (f.type === "textarea") return `<textarea id="${id}" rows="${f.rows || 3}" ${f.required ? "required" : ""}>${esc(v)}</textarea>`;
      if (f.type === "select") return `<select id="${id}">${f.options.map(([k, l]) => `<option value="${esc(k)}" ${String(k) === String(v) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
      if (f.type === "checkbox") return `<input id="${id}" type="checkbox" ${v ? "checked" : ""}>`;
      if (f.type === "checks") return `<span class="checks" id="${id}">${f.options.map(([k, l]) => `<label class="chk"><input type="checkbox" value="${esc(k)}" ${(v || []).includes(k) ? "checked" : ""}> ${esc(l)}</label>`).join("")}</span>`;
      return `<input id="${id}" type="${f.type === "number" ? "number" : "text"}" value="${esc(v)}" ${f.required ? "required" : ""} ${f.max ? `maxlength="${f.max}"` : ""} ${f.placeholder ? `placeholder="${esc(f.placeholder)}"` : ""}>`;
    };
    const card = openDialog(`<form id="askForm" novalidate><div class="top"><div><h2>${esc(title)}</h2>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div><button class="x" type="button" id="askX" aria-label="Close">×</button></div>
      ${fields.map(f => f.type === "checkbox" ? `<label class="field row">${control(f)} ${esc(f.label)}</label>` : `<div class="field"><label for="f-${f.name}">${esc(f.label)}</label>${control(f)}${f.hint ? `<span class="hint">${esc(f.hint)}</span>` : ""}</div>`).join("")}
      <p class="formerr" id="askErr" role="alert" hidden></p>
      <div class="acts"><button class="btn" type="submit">${esc(ok)}</button><button class="btn quiet" type="button" id="askNo">Cancel</button></div></form>`, { label: title });
    let done = false;
    const finish = v => { if (!done) { done = true; closeDialog(); resolve(v); } };
    $("#askX", card).onclick = $("#askNo", card).onclick = () => finish(null);
    card.parentElement.addEventListener("click", e => { if (e.target === card.parentElement) finish(null); }, { once: true });
    $("#askForm", card).onsubmit = e => {
      e.preventDefault();
      const out = {};
      for (const f of fields) {
        const el = $(`#f-${f.name}`, card);
        out[f.name] = f.type === "checkbox" ? el.checked : f.type === "checks" ? [...el.querySelectorAll("input:checked")].map(i => i.value) : f.type === "number" ? (el.value === "" ? null : Number(el.value)) : el.value.trim();
        if (f.required && (out[f.name] === "" || out[f.name] === null)) { $("#askErr", card).textContent = `${f.label} is required.`; $("#askErr", card).hidden = false; el.focus(); return; }
      }
      finish(out);
    };
  });
}

/* A pill with a status colour. `tone` is one of the existing st-* classes. */
export const pill = (text, tone = "") => `<span class="pill ${tone}">${esc(text)}</span>`;
