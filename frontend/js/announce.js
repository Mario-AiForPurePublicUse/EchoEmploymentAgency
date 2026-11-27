import { api } from "./api.js";
import { S, avatar, fullName } from "./state.js";
import { $$, ago, esc, toast } from "./util.js";

const HEART = `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 21s-7.5-4.6-9.6-9.2C.9 8.4 2.8 5 6.2 5c2 0 3.2 1 3.8 2 .6-1 1.8-2 3.8-2 3.4 0 5.3 3.4 3.8 6.8C19.5 16.4 12 21 12 21z"/></svg>`;

/* The announcement board. Everyone can see it and praise what is on it. */
export function announcementsHtml(items) {
  if (!items.length) return `<p class="empty">No announcements yet. When someone is promoted it is posted here, for everyone to see and praise.</p>`;
  return `<ul class="anns">${items.map((a, i) => {
    const mine = a.person === S.me, names = a.praised_by.map(id => id === S.me ? "You" : fullName(id));
    return `<li class="ann" style="--i:${i}" data-id="${a.id}"><div class="ahead">${avatar(a.person, "lg")}<div class="atext"><b>${esc(a.text)}</b>
        ${a.note ? `<p class="anote">“${esc(a.note)}”</p>` : ""}<span class="muted small">Announced by ${esc(a.by === S.me ? "you" : fullName(a.by))} · ${esc(ago(a.at))}</span></div></div>
      <div class="afoot"><button class="praise ${a.praised ? "on" : ""}" type="button" aria-pressed="${a.praised}" ${mine ? "disabled" : ""} title="${mine ? "You can't praise your own promotion" : a.praised ? "Take your praise back" : "Praise this"}">${HEART}<span>${a.praised ? "Praised" : "Praise"}</span></button>
        <span class="small muted aby">${names.length ? `${names.length} ${names.length === 1 ? "praise" : "praises"} · ${esc(names.join(", "))}` : "Be the first to praise"}</span></div></li>`;
  }).join("")}</ul>`;
}

export function bindAnnouncements(root, refresh) {
  $$(".ann", root).forEach(li => {
    const b = li.querySelector(".praise");
    b.onclick = async () => {
      const on = b.getAttribute("aria-pressed") !== "true";
      b.disabled = true;
      try {
        await api(`/announcements/${li.dataset.id}/praise`, { method: on ? "PUT" : "DELETE" });
        if (on) { li.classList.add("burst"); setTimeout(() => li.classList.remove("burst"), 700); }
        await refresh();
      } catch (err) { toast(err.message); b.disabled = false; }
    };
  });
}
