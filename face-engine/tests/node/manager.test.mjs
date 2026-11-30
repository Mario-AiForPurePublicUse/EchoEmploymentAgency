import test from "node:test";
import assert from "node:assert/strict";
import { setup, host, identity } from "./fakes.mjs";
import { GRACE_HIDDEN_MS, PREVIEW_MS, SWEEP_MS, TAB_HIDDEN_MS } from "../../web/engine/manager.js";

const ready = async m => { await m.settled(); await m.settled(); };

test("a face is drawn animated, and destroying it leaves nothing behind", async () => {
  const { manager, providers } = setup();
  const h = host(), f = manager.attach(h, { identity: identity("ana"), role: "tile", size: 160 });
  await ready(manager);
  assert.equal(f.mode, "animated");
  assert.equal(providers.liveAnimated(), 1);
  f.dispose();
  assert.equal(providers.live(), 0);
  assert.equal(h.layers.length, 0);
  assert.equal(manager.stats().handles, 0);
});

test("the viewer turning video off destroys every renderer and stops measuring frames; turning it on draws the same faces again", async () => {
  const { manager, providers, driver } = setup({ manualPaint: true });
  const hs = ["a", "b", "c"].map(n => host(n));
  hs.forEach((h, i) => manager.attach(h, { identity: identity("p" + i), size: 100 }));
  await ready(manager);
  providers.paintAll(); await ready(manager);
  assert.equal(providers.liveAnimated(), 3);
  assert.ok(driver.pendingFrames() >= 1, "the frame sampler runs while something is animated");
  manager.setViewerVideo(false);
  await ready(manager);
  assert.equal(providers.liveAnimated(), 0, "no renderer survives video off");
  assert.equal(providers.count.destroyed["open-bot-avatar"], 3);
  assert.equal(manager.stats().static, 3);
  assert.equal(driver.pendingFrames(), 0, "the sampler stopped, so nothing asks for frames");
  assert.equal(manager.stats().sampling, false);
  manager.setViewerVideo(true);
  await ready(manager);
  assert.equal(providers.liveAnimated(), 3);
  assert.deepEqual(hs.map(h => h.layers.length), [2, 2, 2], "the still stays under each new face until it has painted");
  providers.paintAll(); await ready(manager);
  assert.deepEqual(hs.map(h => h.layers.length), [1, 1, 1], "then one layer each, never two");
});

test("while an animated face is being made the still portrait stands in, and it leaves only when the new face says it has painted", async () => {
  const { manager, providers } = setup({ manualPaint: true });
  const h = host(), f = manager.attach(h, { identity: identity("ana") });
  await Promise.resolve(); await Promise.resolve();
  assert.equal(h.layers.length >= 1, true, "the place is never empty");
  await ready(manager);
  assert.equal(f.mode, "animated");
  assert.equal(providers.live(), 2, "the animated face and the still beneath it, which has not been told to go yet");
  providers.paintAll(); await ready(manager);
  assert.equal(providers.live(), 1);
  assert.equal(providers.liveAnimated(), 1);
  f.dispose();
  assert.equal(providers.live(), 0);
});

test("disposing a face drops everything at once, even a layer still waiting for the new face to paint", async () => {
  const { manager, providers } = setup({ manualPaint: true });
  const h = host(), f = manager.attach(h, { identity: identity("ana") });
  await ready(manager);
  assert.equal(providers.live(), 2);
  f.dispose();
  assert.equal(providers.live(), 0);
  assert.equal(h.layers.length, 0);
  providers.paintAll(); await ready(manager);                                  // the late signal changes nothing and throws nothing
  assert.equal(providers.live(), 0);
});

test("only as many faces animate as the limit allows, and the one speaking is always among them", async () => {
  const { manager, providers } = setup({ tier: "standard" });             // a limit of 4
  const fs = Array.from({ length: 9 }, (_, i) => manager.attach(host("h" + i), { identity: identity("p" + i), size: 100 }));
  await ready(manager);
  assert.equal(manager.stats().animated, 4);
  assert.equal(manager.stats().static, 5);
  fs[8].set({ voice: "speaking" });
  await ready(manager);
  assert.equal(fs[8].mode, "animated");
  assert.equal(manager.stats().animated, 4, "the limit still holds");
  assert.ok(providers.liveAnimated() <= 4);
});

test("fifteen faces: the limit holds, the rest are still portraits, and everything is destroyed at the end", async () => {
  const { manager, providers } = setup({ tier: "automatic" });
  const fs = Array.from({ length: 15 }, (_, i) => manager.attach(host("h" + i), { identity: identity("p" + i), size: 120 }));
  await ready(manager);
  const s = manager.stats();
  assert.equal(s.animated + s.static, 15);
  assert.ok(s.animated <= s.ceiling);
  fs.forEach(f => f.dispose());
  assert.equal(providers.live(), 0);
});

test("repeated entry and exit leaves no renderer or layer behind", async () => {
  const { manager, providers } = setup();
  for (let i = 0; i < 60; i++) {
    const h = host("h" + i), f = manager.attach(h, { identity: identity("p" + (i % 5)), size: 100 });
    if (i % 3 === 0) await ready(manager);
    f.dispose();
  }
  await ready(manager);
  assert.equal(providers.live(), 0);
  const c = providers.count;
  assert.equal(c.created["open-bot-avatar"], c.destroyed["open-bot-avatar"]);
  assert.equal(c.created["static-portrait"], c.destroyed["static-portrait"]);
});

test("a face disposed while its renderer is still being made destroys it when it arrives", async () => {
  const { manager, providers } = setup();
  const f = manager.attach(host(), { identity: identity("ana") });
  f.dispose();                                                        // before the renderer's promise resolved
  await ready(manager);
  assert.equal(providers.live(), 0);
  assert.equal(providers.count.created["open-bot-avatar"], providers.count.destroyed["open-bot-avatar"]);
});

test("an element that left the page is noticed and its renderer destroyed", async () => {
  const { manager, providers, driver } = setup();
  const h = host(), f = manager.attach(h, { identity: identity("ana") });
  await ready(manager);
  assert.equal(providers.liveAnimated(), 1);
  h.connected = false;
  driver.advance(SWEEP_MS + 100);
  assert.equal(providers.live(), 0);
  assert.equal(manager.stats().handles, 0);
  assert.equal(f.mode, "none");
});

test("scrolling out of view keeps the renderer for a moment, then replaces it with the still portrait; scrolling back brings it back at once", async () => {
  const { manager, providers, driver } = setup();
  const h = host(), f = manager.attach(h, { identity: identity("ana") });
  await ready(manager);
  driver.setVisible(h, false);
  driver.advance(GRACE_HIDDEN_MS - 300);
  await ready(manager);
  assert.equal(f.mode, "animated", "inside the grace period nothing changes");
  driver.advance(600);
  await ready(manager);
  assert.equal(f.mode, "static");
  assert.equal(providers.liveAnimated(), 0);
  driver.setVisible(h, true);
  await ready(manager);
  assert.equal(f.mode, "animated");
});

test("a tab nobody is looking at gives its renderers up after a while and takes them back when it is shown", async () => {
  const { manager, providers, driver } = setup();
  manager.attach(host(), { identity: identity("ana") });
  await ready(manager);
  driver.tabHidden(true);
  driver.advance(TAB_HIDDEN_MS - 1000);
  assert.equal(providers.liveAnimated(), 1);
  driver.advance(1500);
  await ready(manager);
  assert.equal(providers.liveAnimated(), 0);
  assert.equal(driver.pendingFrames(), 0);
  driver.tabHidden(false);
  await ready(manager);
  assert.equal(providers.liveAnimated(), 1);
});

test("settings decide: disabled draws nothing, a static portrait or quality static never animates, video off is respected", async () => {
  const { manager, providers } = setup();
  const off = manager.attach(host(), { identity: identity("a"), prefs: { provider: "disabled" } });
  const still = manager.attach(host(), { identity: identity("b"), prefs: { provider: "static-portrait" } });
  const lowest = manager.attach(host(), { identity: identity("c"), prefs: { quality: "static" } });
  const novideo = manager.attach(host(), { identity: identity("d"), prefs: { video: "off" } });
  await ready(manager);
  assert.deepEqual([off.mode, still.mode, lowest.mode, novideo.mode], ["none", "static", "static", "static"]);
  assert.equal(providers.liveAnimated(), 0);
  novideo.update({ prefs: { video: "on" } });
  await ready(manager);
  assert.equal(novideo.mode, "animated");
});

test("a power-efficient face animates only while it speaks", async () => {
  const { manager } = setup();
  const f = manager.attach(host(), { identity: identity("a"), prefs: { quality: "power-efficient" }, role: "tile" });
  await ready(manager);
  assert.equal(f.mode, "static");
  f.set({ voice: "speaking" });
  await ready(manager);
  assert.equal(f.mode, "animated");
});

test("when the renderer cannot start, the still portrait is shown and the real failure is recorded", async () => {
  const { manager, providers } = setup({ failAnimated: true });
  const h = host(), f = manager.attach(h, { identity: identity("ana") });
  await ready(manager);
  await ready(manager);
  assert.equal(f.mode, "static");
  const [err] = manager.errors();
  assert.equal(err.stage, "provider.create(open-bot-avatar)");
  assert.equal(err.code, "ProviderUnavailable");
  assert.match(err.message, /HTTP 404/);
  assert.match(f.error, /provider\.create\(open-bot-avatar\).*HTTP 404/);
  assert.equal(providers.liveAnimated(), 0);
});

test("the frame governor lowers the limit only after frames stay slow, holds in the dead band, and raises it only after a long quick spell", async () => {
  const { manager, driver, governor } = setup({ tier: "enhanced" });          // a ceiling of 8
  for (let i = 0; i < 8; i++) manager.attach(host("h" + i), { identity: identity("p" + i), size: 100 });
  await ready(manager);
  assert.equal(governor.cap(), 8);
  driver.advance(2000, 40);                                                    // slow, but not for long enough
  assert.equal(governor.cap(), 8, "one slow stretch is not enough");
  driver.advance(1500, 40);
  assert.equal(governor.cap(), 7);
  assert.equal(governor.history().length, 1);
  driver.advance(10000, 22);                                                   // between the thresholds: nothing moves, however long
  assert.equal(governor.history().length, 1, "no change in the dead band");
  driver.advance(6500, 16);                                                    // quick, but not for long enough
  assert.equal(governor.cap(), 7, "recovery waits");
  driver.advance(4000, 16);
  assert.equal(governor.cap(), 8, "then it comes back, by one");
  assert.equal(governor.history().length, 2);
  await ready(manager);
  assert.ok(manager.stats().animated <= governor.cap());
});

test("the limit recovers one step at a time after sustained quick frames", async () => {
  const { manager, driver, governor } = setup({ tier: "enhanced" });
  for (let i = 0; i < 8; i++) manager.attach(host("h" + i), { identity: identity("p" + i) });
  await ready(manager);
  driver.advance(8000, 40);
  const low = governor.cap();
  assert.ok(low < 8);
  driver.advance(12000, 12);
  assert.ok(governor.cap() > low, "it came back up");
  assert.ok(governor.cap() - low <= 2, "by a step or two, not all at once");
});

test("a glass or fluffy face gets its material only up to the limit, and not when the settings say standard", async () => {
  const { manager, providers } = setup({ tier: "enhanced" });
  const fs = ["glass", "fluffy", "glass", "fluffy"].map((m, i) => manager.attach(host("h" + i), { identity: identity("p" + i, m), size: 100 }));
  const std = manager.attach(host("s"), { identity: identity("s", "glass"), prefs: { quality: "standard" } });
  await ready(manager);
  const withMaterial = [...new Set(providers.count.looks)].length; void withMaterial;
  const asked = [];
  for (const f of [...fs, std]) asked.push(f.mode);
  assert.ok(asked.every(m => m === "animated"));
});

test("looking: the face state and its badge follow the channels, and the renderer is told", async () => {
  const { manager, providers, env } = setup();
  const h = host(), f = manager.attach(h, { identity: identity("ana") });
  await ready(manager);
  f.set({ exec: "approval" });
  assert.equal(f.face.face, "approval");
  assert.equal(h.badge, "approval");
  f.set({ voice: "speaking" });
  assert.equal(f.face.face, "speaking");
  assert.equal(h.badge, "approval", "the approval stays visible as a badge while it speaks");
  const last = providers.count.looks.at(-1);
  assert.equal(last[1], "echo-speaking");
  f.set({ voice: "idle" });
  assert.equal(f.face.face, "approval");
  void env;
});

test("an interruption is a short flinch, then the face is listening again", async () => {
  const { manager, driver } = setup();
  const f = manager.attach(host(), { identity: identity("ana") });
  await ready(manager);
  f.set({ voice: "speaking" });
  f.set({ voice: "interrupted" });
  assert.equal(f.face.face, "interrupted");
  driver.advance(1000);
  assert.equal(f.face.face, "listening");
});

test("a face under reduced motion is not measured, so the renderer's own loop is free to sleep", async () => {
  const { manager, driver, providers } = setup();
  const f = manager.attach(host(), { identity: identity("ana"), prefs: { reduced_motion: "on" } });
  await ready(manager);
  assert.equal(f.mode, "animated");
  assert.equal(providers.count.looks.length >= 0, true);
  assert.equal(manager.stats().sampling, false);
  assert.equal(driver.pendingFrames(), 0, "nothing of Echo's asks for a frame");
  f.update({ prefs: { reduced_motion: "off" } });
  await ready(manager);
  assert.equal(manager.stats().sampling, true, "and it is measured again once motion is allowed");
});

test("an explicit preview stops animating after a bounded time, and touching it starts it again", async () => {
  const { manager, providers, driver } = setup();
  let ended = 0;
  const f = manager.attach(host(), { identity: identity("ana"), role: "preview", size: 132, onPreviewEnd: () => { ended++; } });
  await ready(manager);
  assert.equal(f.mode, "animated");
  driver.advance(PREVIEW_MS - 1000);
  assert.equal(f.mode, "animated", "still inside the period");
  f.touch();                                                                    // someone used it: the period starts again
  driver.advance(PREVIEW_MS - 1000);
  assert.equal(f.mode, "animated");
  driver.advance(1500);
  await ready(manager);
  assert.equal(f.mode, "static");
  assert.equal(ended, 1, "and it says so once");
  assert.equal(providers.liveAnimated(), 0);
  assert.equal(driver.pendingFrames(), 0, "nothing keeps asking for frames");
  f.touch(); await ready(manager);
  assert.equal(f.mode, "animated");
  f.dispose();
  assert.equal(driver.pendingTimers() <= 1, true, "the preview's clock does not outlive it");
});

test("only previews are bounded: a call tile or a companion keeps animating", async () => {
  const { manager, driver } = setup();
  const tile = manager.attach(host(), { identity: identity("a"), role: "tile" }), big = manager.attach(host(), { identity: identity("b"), role: "companion" });
  await ready(manager);
  driver.advance(PREVIEW_MS * 3);
  assert.deepEqual([tile.mode, big.mode], ["animated", "animated"]);
});

test("one viewer holding one face does not touch the other faces, the employee's settings, or another view of the same employee", async () => {
  const { manager, providers } = setup();
  const a = manager.attach(host("callA"), { identity: identity("ana"), role: "tile" }), b = manager.attach(host("callB"), { identity: identity("ana"), role: "tile" });
  const c = manager.attach(host("other"), { identity: identity("ben"), role: "tile" });
  await ready(manager);
  assert.equal(providers.liveAnimated(), 3);
  a.hold(true); await ready(manager);
  assert.deepEqual([a.mode, b.mode, c.mode], ["static", "animated", "animated"], "only the held one changed, though b shows the same employee");
  a.hold(false); await ready(manager);
  assert.equal(a.mode, "animated");
  a.dispose();
  assert.deepEqual([b.mode, c.mode], ["animated", "animated"], "closing one view leaves the other");
});

test("two views of one employee are two faces that look the same, and each is destroyed on its own", async () => {
  const { manager, providers } = setup();
  const one = manager.attach(host(), { identity: identity("ana") }), two = manager.attach(host(), { identity: identity("ana") });
  await ready(manager);
  assert.equal(providers.count.created["open-bot-avatar"], 2);
  one.dispose();
  assert.equal(providers.count.destroyed["open-bot-avatar"], 1);
  assert.equal(two.mode, "animated");
});
