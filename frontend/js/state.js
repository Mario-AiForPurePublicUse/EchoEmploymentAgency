import { api } from "./api.js";
import { esc } from "./util.js";

/* Who is signed in, who is in the organization, and whether anything answers for the project manager. */
export const S = { people: [], byId: new Map(), me: "", manager: "", board: "", user: null, vocab: {}, managerStatus: { connected: false, note: "" }, products: [], faces: new Map() };

export async function loadPeople() {
  const [r, status, products, faces] = await Promise.all([api("/people"), api("/manager"), api("/products").catch(() => ({ items: [] })), api("/face/identities")]);
  S.products = products.items;      // the products this account may open: each gets its own tab
  S.faces = new Map(faces.items.filter(f => f.status === "approved").map(f => [f.person_id, f]));      // an employee's face, once a person has approved it. A proposed face is shown only in its settings.
  S.people = r.items;
  S.byId = new Map(r.items.map(p => [p.id, p]));
  S.me = r.me;
  S.manager = r.manager;
  S.board = r.board;           // this person's own private Board Room
  S.user = r.user;             // name, account role, what the role may do, preferences
  S.vocab = r.vocabulary;      // ranks, presence labels, the sensitive actions
  S.managerStatus = status;
}

/* May the signed-in account do this? approvals | organization | intelligence | memory | account. The server checks again. */
export const can = capability => !!S.user?.can.includes(capability);

export const person = id => S.byId.get(id);
export const nameOf = id => (id === S.me ? "You" : person(id)?.name ?? id);
export const fullName = id => person(id)?.name ?? id;
/* A draft, suspended or retired employee cannot be put in a conversation or a call, so the pickers do not offer them. */
export const inConversations = p => p.origin !== "external" && (p.kind === "human" || ["approved", "active", "paused", "maintenance"].includes(p.lifecycle));
export const agentList = () => S.people.filter(p => p.kind === "agent" && p.origin !== "external");

function initials(name) {
  const words = String(name).trim().split(/\s+/);
  return (words.length > 1 ? words[0][0] + words[1][0] : words[0][0]).toUpperCase();
}

/* The server-drawn still of an employee's face. The fingerprint is in the address, so a replaced face is fetched again and nothing else is. */
export const portraitSrc = face => `/api/face/portrait/${encodeURIComponent(face.person_id)}.svg?v=${encodeURIComponent(String(face.integrity).slice(0, 12))}`;

/* The round picture for a person: their own photo if they have one, otherwise their initials.
   By default it opens their profile when clicked; pass link=false inside something that is already clickable. */
export function avatar(id, size = "", link = true) {
  const p = person(id), name = p?.name || id;
  const face = S.faces.get(id);
  const inner = face ? `<img src="${esc(portraitSrc(face))}" alt="" decoding="async">` : p?.picture ? `<img src="${esc(p.picture)}" alt="">` : esc(initials(name));
  const attrs = link ? ` role="button" tabindex="0" data-profile="${esc(id)}" aria-label="Open ${esc(name)}'s profile"` : ` aria-hidden="true"`;
  return `<span class="av ${size}${face ? " face" : ""}" style="--c:${esc(p?.color || "#6B7C78")}"${attrs}>${inner}</span>`;
}

export function stack(ids, max = 4) {
  return `<span class="stack">${ids.slice(0, max).map(id => avatar(id, "sm", false)).join("")}</span>`;
}
