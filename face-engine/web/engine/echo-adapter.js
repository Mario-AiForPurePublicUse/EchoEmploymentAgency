/*
 * The Echo adapter: Echo's own words for what an employee is doing, turned into the engine's channels (states.js). It is the only place that knows Echo's vocabulary; the engine
 * knows channels, and nothing else in it mentions a meeting, a call or an approval. If Echo gains a new activity, an unknown word is refused here, with the word, rather than drawn as idle.
 *
 * Echo's meeting activity (policy.ACTIVITY_STATES):
 *   listening  voice: listening          preparing  text: composing         speaking  voice: speaking
 *   working    exec: working             waiting    exec: waiting           muted     voice: muted
 *   disconnected presence: offline
 * A person who left, declined or was removed from the call is offline. Whoever the speaking floor is held by is speaking, whatever their activity says; the floor is the
 * coordinator's decision, and the face follows it.
 */
import { QUIET } from "./states.js";

const ACTIVITY = {
  listening: { voice: "listening" }, preparing: { text: "composing" }, speaking: { voice: "speaking" }, working: { exec: "working" }, waiting: { exec: "waiting" },
  muted: { voice: "muted" }, disconnected: { presence: "offline" },
};
const GONE = new Set(["left", "declined", "removed"]);

export function activityChannels({ activity = "", callState = "joined", holdsFloor = false, approvalPending = false, problem = false } = {}) {
  if (activity && !Object.hasOwn(ACTIVITY, activity)) throw new Error(`Echo reported the activity “${activity}”, which the Face Engine does not know. The ones it knows are: ${Object.keys(ACTIVITY).join(", ")}.`);
  const c = { ...QUIET, ...(activity ? ACTIVITY[activity] : {}) };
  if (GONE.has(callState)) c.presence = "offline";
  if (holdsFloor && c.presence === "online") c.voice = "speaking";
  if (approvalPending) c.exec = "approval";
  if (problem) c.exec = "problem";
  return c;
}

/* A face the viewer talked over: it flinches. The voice channel only; whatever else it was doing carries on. */
export const interrupted = channels => ({ ...channels, voice: "interrupted" });
