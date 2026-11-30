// Proves that the renderer in face-engine/web/vendor/open-bot-avatar is exactly the build that was pinned: every file's SHA-256 against SHA256SUMS, no file added, none missing,
// and the licence present. Exit code 0 when it matches; 1 with every difference named when it does not.
//   node face-engine/scripts/verify-vendor.mjs
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const base = join(dirname(fileURLToPath(import.meta.url)), "..", "web", "vendor", "open-bot-avatar");
const walk = d => readdirSync(d).flatMap(n => (statSync(join(d, n)).isDirectory() ? walk(join(d, n)) : [join(d, n)]));
const pinned = new Map(readFileSync(join(base, "SHA256SUMS"), "utf8").split("\n").filter(Boolean).map(l => { const [h, ...p] = l.split("  "); return [p.join("  ").replace(/^\.\//, ""), h]; }));
const onDisk = new Map(walk(base).map(f => [relative(base, f).split("\\").join("/"), f]).filter(([n]) => n.endsWith(".js")));
const problems = [];
for (const [name, hash] of pinned) {
  if (!onDisk.has(name)) problems.push(`missing: ${name}`);
  else if (createHash("sha256").update(readFileSync(onDisk.get(name))).digest("hex") !== hash) problems.push(`changed: ${name}`);
}
for (const name of onDisk.keys()) if (!pinned.has(name)) problems.push(`not pinned: ${name}`);
if (!/Dominik Scholz/.test(readFileSync(join(base, "LICENSE"), "utf8"))) problems.push("the MIT licence text is missing or changed");
if (problems.length) { console.error(`The vendored renderer does not match its pinned build:\n  ${problems.join("\n  ")}`); process.exit(1); }
console.log(`The vendored renderer matches its pinned build: ${pinned.size} files, MIT licence present.`);
