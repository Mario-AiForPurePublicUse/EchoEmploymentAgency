/*
 * The provider contract: how Echo asks something to draw an employee's face.
 *
 * A provider is { id, label, requires, available(), create(layer, request) }.
 *   requires   what it needs to run, in the words of Echo's resource registry ({ gpu: false } for everything that draws in the browser; an Audio2Face provider would say
 *              { gpu: "nvidia" } and be given its compute through the scheduler like any other GPU job).
 *   available  { ok, reason }: whether it can run here, and, when not, the actual reason.
 *   create     puts the face in `layer` (an empty element the manager owns) and returns an instance, or throws.
 * An instance is { kind: "animated" | "static", look(state, mood), quality(q), destroy(), painted? }. destroy() must remove everything the instance made: elements, listeners and timers.
 * painted() is optional and returns a promise that settles when the instance has put its first picture on screen. A renderer that paints on its first frame, not when it is made, needs it:
 * the face it replaces stays under it until then, so there is never an empty moment. An instance without it counts as painted at once.
 *
 * A provider that cannot run says so, with its reason, when it is asked. It never draws nothing in silence.
 */
export class ProviderUnavailable extends Error {
  constructor(id, reason) {
    super(`The ${id} face provider is not available: ${reason}`);
    this.name = "ProviderUnavailable";
    this.provider = id;
    this.reason = reason;
  }
}

export function createRegistry(list = []) {
  const byId = new Map();
  for (const p of list) byId.set(p.id, p);
  return {
    register(p) { byId.set(p.id, p); },
    get(id) {
      const p = byId.get(id);
      if (!p) throw new Error(`There is no face provider called “${id}”. The ones registered are: ${[...byId.keys()].join(", ")}.`);
      return p;
    },
    all: () => [...byId.values()],
  };
}

/* NVIDIA Audio2Face, prepared and not available. It exists so the contract is exercised and so a settings screen can show it greyed out with its real reason. */
export const audio2face = {
  id: "audio2face",
  label: "NVIDIA Audio2Face",
  requires: { gpu: "nvidia" },
  available: () => ({ ok: false, reason: "No NVIDIA GPU computing resource is connected to Echo, and Audio2Face is not installed. See face-engine/docs/future-gpu.md for what it needs." }),
  create() { throw new ProviderUnavailable("audio2face", this.available().reason); },
};
