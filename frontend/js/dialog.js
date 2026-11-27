import { $, esc } from "./util.js";

/* A centred card over a dimmed page. Esc or a click outside closes it, and focus goes back where it was. */
let opener = null;
let onClose = null;

export function openDialog(html, { label = "Dialog" } = {}) {
  const scrim = $("#scrim");
  opener = document.activeElement;
  scrim.innerHTML = `<div class="pc" role="dialog" aria-modal="true" aria-label="${esc(label)}">${html}</div>`;
  scrim.hidden = false;
  scrim.onclick = e => { if (e.target === scrim) closeDialog(); };
  const card = scrim.firstElementChild;
  const first = $("input, textarea, select, button", card);
  (first || card).focus?.();
  return card;
}

export function closeDialog() {
  const scrim = $("#scrim");
  const cb = onClose;
  onClose = null;
  scrim.hidden = true;
  scrim.innerHTML = "";
  if (opener && document.contains(opener)) opener.focus();
  opener = null;
  if (cb) cb();
}

/* Ask a yes or no question. Resolves true on the confirm button and false on anything else. */
export function confirmDialog(title, text, okLabel = "OK") {
  return new Promise(resolve => {
    const card = openDialog(`<div class="top"><div><h2>${esc(title)}</h2><div class="sub">${esc(text)}</div></div></div>
      <div class="acts"><button class="btn" type="button" id="cdOk">${esc(okLabel)}</button><button class="btn quiet" type="button" id="cdNo">Cancel</button></div>`, { label: title });
    onClose = () => resolve(false);
    $("#cdOk", card).onclick = () => { onClose = null; closeDialog(); resolve(true); };
    $("#cdNo", card).onclick = closeDialog;
  });
}

document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !$("#scrim").hidden) closeDialog();
});
