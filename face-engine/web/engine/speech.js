/*
 * How loud a face is talking, from speech Echo itself is playing.
 *
 * The face moves with how much sound there is, not with what the sounds are: this is a level and a rhythm, not lip-sync, and nothing here claims to match mouth shapes.
 * A level comes from one of three places, in the order the caller can offer them:
 *   an AnalyserNode on audio Echo is playing (the real loudness, read at each frame),
 *   word boundaries from the browser's speech synthesis (a pulse on each word),
 *   or, when neither exists, a steady talking rhythm for as long as the speech is known to be playing.
 * Speech is identified by a session (a call, a companion) and a token (one utterance). Only the current token can move the face: a late boundary, end or level from an utterance
 * that was interrupted or replaced is ignored and counted, so an old sentence can never make a face talk over a newer one.
 */
export function createSpeechTracker({ now = () => performance.now() } = {}) {
  let cur = null;                                   // { session, token, source, analyser, data, pulseAt, pulse, startedAt }
  let level = 0;
  const stats = { started: 0, ended: 0, interrupted: 0, stale: 0 };
  const current = (session, token) => cur && cur.session === session && cur.token === token;

  const read = t => {
    if (!cur) return 0;
    if (cur.analyser) {
      cur.analyser.getByteTimeDomainData(cur.data);
      let peak = 0;
      for (const v of cur.data) peak = Math.max(peak, Math.abs(v - 128));
      return Math.min(1, peak / 40);
    }
    if (cur.pulseAt != null && cur.source === "boundary") return cur.pulse * Math.exp(-(t - cur.pulseAt) / 160);
    return 0.35 + 0.2 * (0.5 + 0.5 * Math.sin((t - cur.startedAt) / 95));       // a steady rhythm: speech is known to be playing, and nothing says how loud
  };

  return {
    begin(session, token) { cur = { session, token, source: "rhythm", analyser: null, data: null, pulseAt: null, pulse: 0, startedAt: now() }; stats.started++; level = 0; return true; },
    boundary(session, token, strength = 1) {
      if (!current(session, token)) { stats.stale++; return false; }
      cur.source = cur.analyser ? "analyser" : "boundary"; cur.pulseAt = now(); cur.pulse = Math.min(1, 0.45 + 0.55 * strength);
      return true;
    },
    analyser(session, token, node) {
      if (!current(session, token)) { stats.stale++; return false; }
      cur.analyser = node; cur.data = new Uint8Array(node.fftSize); cur.source = "analyser";
      return true;
    },
    end(session, token) { if (!current(session, token)) { stats.stale++; return false; } cur = null; level = 0; stats.ended++; return true; },
    interrupt(session) { if (cur && cur.session === session) { cur = null; level = 0; stats.interrupted++; return true; } return false; },
    /* The level now, smoothed so a face does not jitter: it rises quickly and falls slowly. */
    level() { const t = now(), raw = read(t); level = raw > level ? raw : level + (raw - level) * 0.25; return level; },
    speaking: () => !!cur,
    source: () => (cur ? cur.source : "none"),
    token: () => (cur ? cur.token : null),
    stats: () => ({ ...stats }),
  };
}
