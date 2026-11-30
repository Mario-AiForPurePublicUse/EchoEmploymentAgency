/*
 * How many faces may be animated at once, and when that number changes.
 *
 * It is a plain object with no browser in it, so a fake clock can drive it in tests. The limit starts at what the tier and the computer allow and moves by one at a time:
 *   down when frames are slow (the smoothed frame time stays above DOWN_MS for DOWN_FOR_MS),
 *   up when they are comfortably quick (below UP_MS for UP_FOR_MS), and never again sooner than COOLDOWN_MS after a change.
 * The gap between the thresholds and the waiting times are the hysteresis: a face does not flicker between animated and still because one frame was slow.
 */
export const TIERS = { automatic: null, standard: 4, enhanced: 8, "power-efficient": 2, static: 0 };
export const DOWN_MS = 26, UP_MS = 19, DOWN_FOR_MS = 2500, UP_FOR_MS = 8000, COOLDOWN_MS = 4000, MIN_CAP = 1;

export function ceilingFor(tier, { cores = 4, memory = 4 } = {}) {
  if (!(tier in TIERS)) throw new Error(`“${tier}” is not a quality tier. The tiers are: ${Object.keys(TIERS).join(", ")}.`);
  if (TIERS[tier] != null) return TIERS[tier];
  return cores >= 8 && memory >= 8 ? 6 : cores >= 4 ? 4 : 2;
}

export function createGovernor({ tier = "automatic", hardware = {}, now = () => performance.now() } = {}) {
  let ceiling = ceilingFor(tier, hardware), cap = ceiling, ema = 0, slowSince = null, quickSince = null, changedAt = -Infinity;
  const log = [];
  const move = (to, why) => { if (to !== cap) { log.push({ at: now(), from: cap, to, why }); cap = to; changedAt = now(); } slowSince = quickSince = null; };
  return {
    cap: () => cap,
    ceiling: () => ceiling,
    ema: () => ema,
    history: () => log.slice(),
    setTier(next) { tier = next; ceiling = ceilingFor(next, hardware); cap = ceiling; slowSince = quickSince = null; changedAt = -Infinity; return cap; },
    /* One frame took `dt` ms. Returns true when the limit changed. */
    observe(dt) {
      const t = now();
      ema = ema ? ema * 0.9 + dt * 0.1 : dt;
      if (ceiling === 0) return false;
      const before = cap;
      if (ema > DOWN_MS) { quickSince = null; slowSince ??= t; if (t - slowSince >= DOWN_FOR_MS && t - changedAt >= COOLDOWN_MS && cap > MIN_CAP) move(cap - 1, `frames took ${ema.toFixed(1)} ms`); }
      else if (ema < UP_MS) { slowSince = null; quickSince ??= t; if (t - quickSince >= UP_FOR_MS && t - changedAt >= COOLDOWN_MS && cap < ceiling) move(cap + 1, `frames took ${ema.toFixed(1)} ms`); }
      else { slowSince = quickSince = null; }
      return cap !== before;
    },
  };
}
