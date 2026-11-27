export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const ENT = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ENT[c]);

const when = iso => new Date(iso);
export const clock = iso => when(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
export const dateTime = iso => when(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

export function dayLabel(iso) {
  const d = when(iso), today = new Date(), yest = new Date(Date.now() - 864e5);
  const same = (a, b) => a.toDateString() === b.toDateString();
  if (same(d, today)) return "Today";
  if (same(d, yest)) return "Yesterday";
  return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}

export function ago(iso) {
  const s = Math.max(0, (Date.now() - when(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 30) return `${Math.floor(s / 86400)} d ago`;
  return when(iso).toLocaleDateString([], { month: "short", day: "numeric" });
}

/* A new request ID. Sending the same one twice runs the action once. getRandomValues works on plain http (a Tailscale address), crypto.randomUUID does not. */
export const newKey = () => [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, "0")).join("");

/* Tell the rest of the page that tasks, approvals or people changed, so counts update at once. */
export const notifyChange = () => window.dispatchEvent(new Event("echo:changed"));

/* Shown at once while a screen gets its content. Says nothing, so there is no word to read twice. */
export const skeleton = () => `<div class="skel" role="status" aria-label="Opening"><i></i><i></i><i></i></div>`;

let toastTimer;
export function toast(message, ms = 4500) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("on"), ms);
}

/* localStorage can be blocked; the page must work without it. */
export const store = {
  get(key, fallback = null) { try { const v = localStorage.getItem("eea." + key); return v === null ? fallback : v; } catch (_) { return fallback; } },
  set(key, value) { try { localStorage.setItem("eea." + key, value); } catch (_) { /* ignore */ } },
};
