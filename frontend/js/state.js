import { api } from "./api.js";
import { esc } from "./util.js";

/* Who is on the team. Loaded once at start and again after a change. */
export const S = { people: [], byId: new Map(), me: "krish", manager: "claude-krish" };

export async function loadPeople() {
  const r = await api("/people");
  S.people = r.items;
  S.byId = new Map(r.items.map(p => [p.id, p]));
  S.me = r.me;
  S.manager = r.manager;
}

export const person = id => S.byId.get(id);
export const nameOf = id => (id === S.me ? "You" : person(id)?.name ?? id);
export const fullName = id => person(id)?.name ?? id;
export const agentList = () => S.people.filter(p => p.kind === "agent");
export const subagentList = () => S.people.filter(p => p.role === "subagent");

function initials(name) {
  const words = String(name).trim().split(/\s+/);
  return (words.length > 1 ? words[0][0] + words[1][0] : words[0][0]).toUpperCase();
}

/* The round picture for a person or agent. Decorative: the name is always written next to it. */
export function avatar(id, size = "") {
  const p = person(id);
  return `<span class="av ${size}" style="--c:${esc(p?.color || "#6B7C78")}" aria-hidden="true">${esc(initials(p?.name || id))}</span>`;
}

export function stack(ids, max = 4) {
  return `<span class="stack">${ids.slice(0, max).map(id => avatar(id, "sm")).join("")}</span>`;
}
