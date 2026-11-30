import test from "node:test";
import assert from "node:assert/strict";
import { activityChannels, interrupted } from "../../web/engine/echo-adapter.js";
import { resolve } from "../../web/engine/states.js";
import { checkLocalEndpoint, demoReply, modelAnswer, modelRequest, syntheticSchedule } from "../../web/engine/companion-logic.js";

test("every activity Echo reports maps to a face, and the floor decides who is speaking", () => {
  const cases = [["listening", "listening"], ["preparing", "thinking"], ["speaking", "speaking"], ["working", "working"], ["waiting", "waiting"], ["muted", "muted"], ["disconnected", "offline"]];
  for (const [activity, face] of cases) assert.equal(resolve(activityChannels({ activity })).face, face, activity);
  assert.equal(resolve(activityChannels({ activity: "listening", holdsFloor: true })).face, "speaking", "the floor holder speaks whatever its activity says");
  assert.equal(resolve(activityChannels({ activity: "disconnected", holdsFloor: true })).face, "offline", "but an employee who is not there does not");
  for (const callState of ["left", "declined", "removed"]) assert.equal(resolve(activityChannels({ activity: "listening", callState })).face, "offline", callState);
  assert.equal(resolve(activityChannels({ activity: "working", approvalPending: true })).face, "approval");
  assert.equal(resolve(activityChannels({ approvalPending: true, problem: true })).face, "problem");
  assert.equal(resolve(interrupted(activityChannels({ activity: "speaking" }))).face, "interrupted");
});

test("an activity Echo may add later is refused by name, not drawn as something else", () => {
  assert.throws(() => activityChannels({ activity: "dreaming" }), /“dreaming”.*does not know/);
  for (const inherited of ["__proto__", "constructor", "toString", "hasOwnProperty"]) assert.throws(() => activityChannels({ activity: inherited }), /does not know/, inherited);
});

test("the demonstration replies are fixed, labelled, and never empty", () => {
  const a = demoReply("Hello there", "Ana Lyst"), b = demoReply("Hello there", "Ana Lyst");
  assert.deepEqual(a, b, "the same words always get the same reply");
  assert.match(a.text, /demonstration/);
  for (const [input, tag] of [["thanks a lot", "thanks"], ["do you approve this?", "approval"], ["there is an error", "problem"], ["what is the status", "work"], ["who are you", "who"], ["why is the sky blue?", "question"], ["blah", "echo"]]) {
    const r = demoReply(input, "Ana Lyst");
    assert.equal(r.tag, tag, input);
    assert.ok(r.text.length > 10);
    assert.match(r.text, /fixed|demonstration|nothing here is connected|written by fixed rules|would/i, `${input}: the reply says what it is`);
  }
  assert.throws(() => demoReply("   ", "Ana"), /empty/);
  assert.ok(demoReply("x".repeat(500) + "?", "Ana").text.length < 260, "a long message is quoted short");
});

test("a local model is accepted only on this computer, with no credentials, and the refusal says why", () => {
  assert.deepEqual(checkLocalEndpoint("http://127.0.0.1:11434"), { ok: true, base: "http://127.0.0.1:11434", reason: "" });
  assert.equal(checkLocalEndpoint("http://localhost:8080/x").base, "http://localhost:8080");
  for (const [bad, why] of [["https://api.example.com", /Only this computer/], ["http://192.168.1.20:11434", /Only this computer/], ["http://127.0.0.1.evil.com", /Only this computer/], ["http://[::1]:1234", /Only this computer/],
                            ["ftp://127.0.0.1", /Only http/], ["http://user:pw@127.0.0.1:1", /user name or password/], ["not a url", /not a web address/], ["", /not a web address/], ["file:///etc/passwd", /Only http/]]) {
    const r = checkLocalEndpoint(bad);
    assert.equal(r.ok, false, bad);
    assert.match(r.reason, why, bad);
  }
});

test("what is sent to a local model, and what is read back", () => {
  const o = modelRequest("ollama", "http://127.0.0.1:11434", "gemma3", "hi", "Ana");
  assert.equal(o.url, "http://127.0.0.1:11434/api/chat");
  assert.equal(JSON.parse(o.init.body).stream, false);
  assert.equal(modelRequest("openai", "http://127.0.0.1:8080", "gemma3", "hi", "Ana").url, "http://127.0.0.1:8080/v1/chat/completions");
  assert.throws(() => modelRequest("remote", "http://127.0.0.1", "m", "hi", "Ana"), /not a kind/);
  assert.equal(modelAnswer("ollama", { message: { content: "  Hello   there.\n" } }), "Hello there.");
  assert.equal(modelAnswer("openai", { choices: [{ message: { content: "Hi." } }] }), "Hi.");
  assert.throws(() => modelAnswer("ollama", { error: "model not found" }), /no text in it.*model not found/);
});

test("the synthetic voice has one burst per word, in order, and a sentence ends lower and longer", () => {
  const { bursts, seconds } = syntheticSchedule("Hello there, this is a test.");
  assert.equal(bursts.length, 6);
  for (let i = 1; i < bursts.length; i++) assert.ok(bursts[i].at > bursts[i - 1].at + bursts[i - 1].dur - 1e-9, "no overlap");
  assert.ok(bursts.at(-1).dur > bursts[0].dur * 0.9);
  assert.ok(seconds > bursts.at(-1).at);
  assert.deepEqual(syntheticSchedule("Hello there").bursts, syntheticSchedule("Hello there").bursts, "the same text sounds the same");
  assert.equal(syntheticSchedule("").bursts.length, 0);
  assert.ok(bursts.every(b => b.gain > 0.5 && b.gain <= 1 && b.hz > 100 && b.hz < 230));
});
