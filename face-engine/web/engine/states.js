/*
 * What a face shows, and how Echo decides.
 *
 * An employee's situation is four independent channels. Each can change on its own and none overwrites another:
 *   presence  online | offline
 *   voice     idle | listening | speaking | muted | interrupted
 *   text      idle | composing
 *   exec      idle | working | waiting | approval | blocked | problem | done      (what its work is doing: not what it is saying)
 * plus `positive`, a short acknowledgment.
 *
 * resolve() turns them into one face state and at most one badge. The face keeps the employee recognizable: the body never gives way to a symbol (the renderer's own `thinking` and
 * `blocked` states do that, so Echo does not use them) and a badge is a small round mark in a corner. Conversation wins the face, because that is what people look at: while an
 * employee is speaking the face speaks, and a problem or a pending approval shows as the badge until the voice goes quiet.
 *
 * Precedence, first match wins:                                   face
 *   offline                                                       offline        (eyes closed, dimmed)
 *   voice speaking                                                speaking
 *   voice interrupted                                             interrupted    (a short flinch, then listening)
 *   exec problem or blocked                                       problem
 *   exec approval                                                 approval
 *   voice muted                                                   muted
 *   voice listening                                               listening
 *   exec working                                                  working
 *   exec waiting                                                  waiting        (the renderer's own waiting state)
 *   text composing                                                thinking       (the face stays; the renderer's marks do not replace it)
 *   positive, or exec done                                        positive       (happy eyes and a small hop)
 *   otherwise                                                     idle
 * The badge is the most important of these that is true: problem, approval, muted, working, waiting, offline, thinking. It shows whatever the face is doing, because a tilted head or
 * narrowed eyes alone do not say "muted" or "waiting for approval". Speaking, listening, interrupted and positive have no badge: the face itself says it.
 */
export const CHANNELS = {
  presence: ["online", "offline"],
  voice: ["idle", "listening", "speaking", "muted", "interrupted"],
  text: ["idle", "composing"],
  exec: ["idle", "working", "waiting", "approval", "blocked", "problem", "done"],
};
export const QUIET = { presence: "online", voice: "idle", text: "idle", exec: "idle", positive: false };
export const FACE_STATES = ["idle", "listening", "speaking", "thinking", "working", "waiting", "approval", "muted", "interrupted", "offline", "positive", "problem"];
export const BADGES = { problem: "Reporting a problem", approval: "Waiting for approval", muted: "Muted", working: "Working", waiting: "Waiting", offline: "Offline", thinking: "Thinking" };

export function resolve(channels = {}) {
  const c = { ...QUIET, ...channels };
  for (const [name, allowed] of Object.entries(CHANNELS)) if (!allowed.includes(c[name])) throw new Error(`“${c[name]}” is not a ${name} state. The ones Echo knows are: ${allowed.join(", ")}.`);
  const problem = c.exec === "problem" || c.exec === "blocked";
  let face = "idle";
  if (c.presence === "offline") face = "offline";
  else if (c.voice === "speaking") face = "speaking";
  else if (c.voice === "interrupted") face = "interrupted";
  else if (problem) face = "problem";
  else if (c.exec === "approval") face = "approval";
  else if (c.voice === "muted") face = "muted";
  else if (c.voice === "listening") face = "listening";
  else if (c.exec === "working") face = "working";
  else if (c.exec === "waiting") face = "waiting";
  else if (c.text === "composing") face = "thinking";
  else if (c.positive || c.exec === "done") face = "positive";
  const candidates = [["problem", problem], ["approval", c.exec === "approval"], ["muted", c.voice === "muted"], ["working", c.exec === "working"], ["waiting", c.exec === "waiting"],
                      ["offline", c.presence === "offline"], ["thinking", c.text === "composing"]];
  const badge = candidates.find(([, on]) => on)?.[0] ?? null;
  return { face, mood: face === "positive" ? "happy" : "neutral", badge, label: badge ? BADGES[badge] : "", speaking: face === "speaking" };
}

const clamp01 = v => Math.min(1, Math.max(0, v));

/*
 * The renderer's pose for each Echo face state, written against its experimental custom-state API (a state is { id, pose(ctx) } and returns what differs from the resting pose).
 * Every pose starts from ctx.rest(): the calm breathing, swaying, blinking and glancing of a bot with nothing to do. `ctx.live` is 0 under reduced motion, so the motion stops and
 * the eyes alone show the state. `level` is the speech level, 0..1, read at each frame.
 */
export function createPoses(level = () => 0) {
  const def = (name, pose) => ({ id: `echo-${name}`, pose });
  return {
    listening: def("listening", c => { const r = c.rest(1.3); return { ...r, gazeX: 0.14 * c.wave(7), gazeY: 0, roll: r.roll + 1.2 * c.wave(9) }; }),
    speaking: def("speaking", c => {
      const r = c.rest(1.1), l = clamp01(level()) * c.live;
      return { ...r, lift: r.lift - 1.8 * l, sy: r.sy * (1 + 0.045 * l), sx: r.sx * (1 - 0.03 * l), roll: r.roll + 1.6 * l * c.wave(1.15), gazeX: 0.1 * c.wave(4), gazeY: 0, squintL: 0, squintR: 0 };
    }),
    thinking: def("thinking", c => { const r = c.rest(1.4); return { ...r, gazeX: -0.5 + 0.1 * c.wave(3), gazeY: -0.6, roll: r.roll - 2 * c.live }; }),
    working: def("working", c => { const r = c.rest(1.2); return { ...r, gazeX: 0.25 * c.wave(3.1), gazeY: 0.55 + 0.1 * c.wave(2.2), pitch: r.pitch + 0.05, roll: 2.2 * c.live }; }),
    approval: def("approval", c => { const r = c.rest(1.5); return { ...r, roll: 5 * c.live + c.wave(6), gazeX: 0, gazeY: -0.1, pitch: r.pitch + 0.08 * c.live }; }),
    muted: def("muted", c => { const r = c.rest(1.8); return { ...r, squintL: 0.45, squintR: 0.45, gazeX: 0, gazeY: 0.3 }; }),
    interrupted: def("interrupted", c => {
      const r = c.rest(1.2), age = c.stateAge ?? 0, k = c.live * clamp01(1 - age / 0.5);
      return { ...r, sy: r.sy * (1 - 0.06 * k), lift: r.lift + 0.8 * k, pitch: r.pitch - 0.15 * k, gazeX: -0.4 * k, squintL: 0.3 * (1 - clamp01(age / 0.5)), squintR: 0.3 * (1 - clamp01(age / 0.5)) };
    }),
    offline: def("offline", c => ({ ...c.base, blink: 1, gazeX: 0, gazeY: 0, lift: 0, sx: 1, sy: 1 })),
    positive: def("positive", c => {
      const r = c.rest(1.1), age = c.stateAge ?? 0, h = age < 1.2 ? Math.abs(Math.sin(age * Math.PI * 2.2)) * (1 - age / 1.2) : 0;
      return { ...r, lift: r.lift - 3 * h * c.live };
    }),
    problem: def("problem", c => { const r = c.rest(1.5); return { ...r, roll: -4 * c.live, gazeX: -0.35, gazeY: 0.5, squintL: 0.2, squintR: 0.35 }; }),
  };
}

/* What the renderer is given for a face state: the renderer's own state by name where it already fits, otherwise the pose above. */
export function rendererState(face, poses) {
  if (face === "idle" || face === "waiting") return face;
  if (typeof face !== "string" || !Object.hasOwn(poses, face)) throw new Error(`There is no pose for the face state “${String(face)}”.`);   // own entries only: "__proto__" and "constructor" are not states
  return poses[face];
}
