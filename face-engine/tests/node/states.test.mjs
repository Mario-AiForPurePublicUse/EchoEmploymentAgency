import test from "node:test";
import assert from "node:assert/strict";
import { resolve, createPoses, rendererState, FACE_STATES } from "../../web/engine/states.js";
import { createSpeechTracker } from "../../web/engine/speech.js";
import { checkIdentity, requireIdentity } from "../../web/engine/identity.js";
import { identity } from "./fakes.mjs";

test("every channel value maps to a face, and the precedence is the documented one", () => {
  const cases = [
    [{}, "idle", null], [{ presence: "offline", voice: "speaking" }, "offline", "offline"], [{ voice: "speaking", exec: "problem" }, "speaking", "problem"],
    [{ voice: "interrupted" }, "interrupted", null], [{ exec: "problem", voice: "listening" }, "problem", "problem"], [{ exec: "blocked" }, "problem", "problem"],
    [{ exec: "approval", voice: "muted" }, "approval", "approval"], [{ exec: "problem", exec2: 1, voice: "muted" }, "problem", "problem"], [{ voice: "muted" }, "muted", "muted"],
    [{ voice: "listening" }, "listening", null], [{ exec: "working" }, "working", "working"], [{ exec: "waiting" }, "waiting", "waiting"], [{ text: "composing" }, "thinking", "thinking"],
    [{ positive: true }, "positive", null], [{ exec: "done" }, "positive", null], [{ voice: "listening", exec: "working" }, "listening", "working"],
    [{ voice: "speaking", text: "composing" }, "speaking", "thinking"],
  ];
  for (const [channels, face, badge] of cases) { const { exec2, ...c } = channels; void exec2; const r = resolve(c); assert.equal(r.face, face, JSON.stringify(channels)); assert.equal(r.badge, badge, JSON.stringify(channels)); }
  assert.equal(resolve({ positive: true }).mood, "happy");
  assert.equal(resolve({ voice: "speaking" }).speaking, true);
});

test("an unknown state is refused with the value, not drawn as something else", () => {
  assert.throws(() => resolve({ voice: "shouting" }), /“shouting” is not a voice state/);
  assert.throws(() => resolve({ exec: "on-fire" }), /“on-fire” is not a exec state/);
});

test("the three channels are independent: one change never rewrites another", () => {
  const base = { voice: "listening", exec: "working", text: "composing" };
  assert.equal(resolve({ ...base, exec: "idle" }).face, "listening");
  assert.equal(resolve({ ...base, voice: "idle" }).face, "working");
  assert.equal(resolve({ ...base, voice: "idle", exec: "idle" }).face, "thinking");
});

test("every face state has a pose and none of them is the renderer's body-replacing state", () => {
  const poses = createPoses(() => 0.5);
  for (const s of FACE_STATES) {
    const st = rendererState(s, poses);
    if (typeof st === "string") assert.ok(["idle", "waiting"].includes(st), `${s} would use a renderer state that hides the face: ${st}`);
    else { assert.match(st.id, /^echo-/); assert.equal(typeof st.pose, "function"); }
  }
});

test("poses work from the resting pose, move with the speech level, and hold still under reduced motion", () => {
  let level = 0;
  const poses = createPoses(() => level);
  const rest = pace => ({ lift: 0, sx: 1, sy: 1, roll: 0, pitch: 0.2, blink: 0, squintL: 0, squintR: 0, gazeX: 0, gazeY: 0, pace });
  const ctx = (live, extra = {}) => ({ live, wave: () => (live ? 1 : 0), rest, base: rest(1), stateAge: 0.1, ...extra });
  level = 0; const quiet = poses.speaking.pose(ctx(1));
  level = 1; const loud = poses.speaking.pose(ctx(1));
  assert.ok(loud.sy > quiet.sy && loud.lift < quiet.lift, "a louder voice moves the body more");
  const still = poses.speaking.pose(ctx(0));
  assert.equal(still.sy, 1); assert.equal(still.lift, 0);
  assert.equal(poses.offline.pose(ctx(1)).blink, 1, "an offline face has its eyes closed");
  assert.ok(poses.interrupted.pose(ctx(1, { stateAge: 0 })).gazeX < 0);
});

test("speech: only the current utterance can move the face, an interruption ends it, a late event is ignored and counted", () => {
  let t = 0;
  const sp = createSpeechTracker({ now: () => t });
  assert.equal(sp.speaking(), false);
  sp.begin("call-1", "tok-1");
  assert.equal(sp.speaking(), true);
  assert.equal(sp.source(), "rhythm");
  assert.equal(sp.boundary("call-1", "tok-1", 1), true);
  assert.equal(sp.source(), "boundary");
  t = 10; const during = sp.level();
  assert.ok(during > 0.5);
  t = 700; for (let i = 0; i < 20; i++) { t += 16; sp.level(); }
  assert.ok(sp.level() < 0.1, "it fades between words");
  sp.interrupt("call-1");
  assert.equal(sp.speaking(), false);
  assert.equal(sp.boundary("call-1", "tok-1"), false, "a late boundary from the interrupted utterance");
  assert.equal(sp.end("call-1", "tok-1"), false);
  sp.begin("call-1", "tok-2");
  assert.equal(sp.end("call-1", "tok-1"), false, "the old end cannot stop the new utterance");
  assert.equal(sp.speaking(), true);
  assert.equal(sp.end("call-1", "tok-2"), true);
  assert.deepEqual(sp.stats(), { started: 2, ended: 1, interrupted: 1, stale: 3 });
});

test("speech: an analyser gives the real loudness", () => {
  const sp = createSpeechTracker({ now: () => 0 });
  const node = { fftSize: 32, getByteTimeDomainData(a) { a.fill(128); a[3] = 128 + 60; } };
  sp.begin("s", "t");
  assert.equal(sp.analyser("s", "t", node), true);
  assert.equal(sp.source(), "analyser");
  assert.ok(sp.level() > 0.8);
});

test("an identity with anything the renderer should not get is refused, with the reason", () => {
  assert.deepEqual(checkIdentity(identity("ana")), []);
  const bad = (mutate, match) => { const i = structuredClone(identity("ana")); mutate(i); const e = checkIdentity(i); assert.ok(e.some(x => match.test(x)), `${match}: ${JSON.stringify(e)}`); };
  bad(i => { i.definition.body.path = "M0 0 <script>alert(1)</script>"; }, /path may only use/);
  bad(i => { i.definition.body.path = "url(https://example.com/x.svg)"; }, /path may only use/);
  bad(i => { i.definition.body.path = "M0 0L1 1".padEnd(1300, "1"); }, /1200/);
  bad(i => { i.body_color = "red"; }, /body_color/);
  bad(i => { i.body_color = "#FF0000"; }, /body_color/);
  bad(i => { i.eye_color = "url(#x)"; }, /eye_color/);
  bad(i => { i.definition.extra = "<svg onload=1>"; }, /exactly/);
  bad(i => { i.definition.eyes.scale = 9; }, /scale/);
  bad(i => { i.definition.eyes.x = NaN; }, /eyes\.x/);
  bad(i => { i.definition.name = "<b>x</b>"; }, /name/);
  bad(i => { i.material = "chrome"; }, /material/);
  bad(i => { i.depth = 99; }, /depth/);
  bad(i => { i.person_id = "../../etc/passwd"; }, /person_id/);
  assert.throws(() => requireIdentity({ person_id: "x" }), /was refused/);
});
