export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const ENT = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ENT[c]);

const when = iso => new Date(iso);
export const clock = iso => when(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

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

/* Shown at once while a screen gets its content. Says nothing, so there is no word to read twice. */
export const skeleton = () => `<div class="skel" role="status" aria-label="Opening"><i></i><i></i><i></i></div>`;

export const nfmt = n => Number(n || 0).toLocaleString();
export function compact(n) {
  n = Number(n || 0);
  if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + "k";
  return String(n);
}

/* Tell the rest of the page that tickets or decisions changed, so the badge and tab title update at once. */
export const notifyChange = () => window.dispatchEvent(new Event("echo:changed"));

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
