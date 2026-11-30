import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { createPoses, rendererState, resolve } from "../../web/engine/states.js";
import { checkIdentity } from "../../web/engine/identity.js";
import { identity } from "./fakes.mjs";

const web = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "web");
const engineFiles = readdirSync(join(web, "engine")).filter(f => f.endsWith(".js")).map(f => [f, readFileSync(join(web, "engine", f), "utf8")]);
const strip = src => src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");

test("the engine never reaches the network, a camera or microphone, storage, or runs text as code", () => {
  const banned = [[/\bfetch\s*\(/, "fetch"], [/XMLHttpRequest/, "XMLHttpRequest"], [/WebSocket/, "WebSocket"], [/sendBeacon/, "sendBeacon"], [/getUserMedia|mediaDevices/, "camera or microphone"],
                  [/localStorage|sessionStorage|indexedDB|document\.cookie/, "storage"], [/\beval\s*\(|new Function\b/, "running text as code"], [/innerHTML|insertAdjacentHTML|document\.write/, "markup from a string"],
                  [/importScripts|serviceWorker/, "workers"]];
  for (const [file, src] of engineFiles) for (const [pattern, what] of banned) assert.equal(pattern.test(strip(src)), false, `${file} uses ${what}`);
});

test("the engine imports nothing from outside this folder except the vendored renderer, and names no other site", () => {
  for (const [file, src] of engineFiles) {
    for (const [, target] of strip(src).matchAll(/(?:from|import\()\s*["'`]([^"'`]+)["'`]/g)) assert.ok(target.startsWith("./") || target.startsWith("../vendor/") || target.startsWith("node:"), `${file} imports ${target}`);
    assert.equal(/https?:\/\/(?!127\.0\.0\.1|localhost|www\.w3\.org)/.test(strip(src).replace(/"http:\/\/www\.w3\.org\/2000\/svg"/g, "")), false, `${file} names another site`);
  }
});

test("a state identifier that is not one of Echo's is refused wherever it could enter, and no stored value can become a pose", () => {
  const poses = createPoses();
  for (const bad of ["__proto__", "constructor", "toString", "hasOwnProperty", "<script>", "../idle", "", "IDLE", "idle ", null, undefined, 5]) {
    assert.throws(() => rendererState(bad, poses), /no pose|Cannot|not/i, String(bad));
  }
  for (const [channel, value] of [["voice", "__proto__"], ["exec", "constructor"], ["text", "<img onerror=x>"], ["presence", "toString"]]) assert.throws(() => resolve({ [channel]: value }), /is not a/, `${channel}=${value}`);
  const withFunction = structuredClone(identity("ana")); withFunction.definition.state = "function(){}"; withFunction.definition.pose = "() => 1";
  assert.ok(checkIdentity(withFunction).some(e => /exactly/.test(e)), "a definition cannot carry a state or pose");
  assert.equal(Object.keys(poses).every(k => typeof poses[k].pose === "function" && poses[k].id.startsWith("echo-")), true, "poses are application code");
});

test("the poses are the only code that decides how a face moves: nothing stored or received is called as a function", () => {
  const src = strip(readFileSync(join(web, "engine", "states.js"), "utf8")) + strip(readFileSync(join(web, "engine", "manager.js"), "utf8"));
  assert.equal(/\[\s*(?:state|channels?|face|name)\s*\]\s*\(/.test(src), false, "no call through a computed name");
});
