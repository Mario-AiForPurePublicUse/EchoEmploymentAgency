import { $, esc } from "./util.js";

/* A sheet that slides in from the right: a task, or a person's profile. Esc, the close button or a click outside closes it. */
let opener = null;
let onClose = null;

function host() {
  let el = $("#dscrim");
  if (!el) {
    document.body.insertAdjacentHTML("beforeend", `<div class="dscrim" id="dscrim" hidden><aside class="drawer" id="drawer" role="dialog" aria-modal="true"></aside></div>`);
    el = $("#dscrim");
    el.onclick = e => { if (e.target === el) closeDrawer(); };
    document.addEventListener("keydown", e => { if (e.key === "Escape" && !el.hidden && $("#scrim").hidden) closeDrawer(); });
  }
  return el;
}

/* Open (or refill) the drawer. `closed` runs when it is closed. Returns the drawer element. */
export function openDrawer(html, { label = "Details", closed = null } = {}) {
  const el = host();
  if (el.hidden) opener = document.activeElement;
  onClose = closed;
  const drawer = $("#drawer");
  drawer.setAttribute("aria-label", esc(label));
  drawer.innerHTML = html;
  el.hidden = false;
  return drawer;
}

export const drawerIsOpen = () => !!$("#dscrim") && !$("#dscrim").hidden;

export function closeDrawer() {
  const el = $("#dscrim");
  if (!el || el.hidden) return;
  const cb = onClose;
  onClose = null;
  el.hidden = true;
  $("#drawer").innerHTML = "";
  if (opener && document.contains(opener)) opener.focus();
  opener = null;
  if (cb) cb();
}
