// How much the browser downloads for the Face Engine, in bytes, raw and gzipped, split into what a page always needs and what it loads only when asked.
//   node face-engine/scripts/measure-bundle.mjs            prints a table
//   node face-engine/scripts/measure-bundle.mjs --json     prints JSON
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const web = join(dirname(fileURLToPath(import.meta.url)), "..", "web");
const walk = d => readdirSync(d).flatMap(n => (statSync(join(d, n)).isDirectory() ? walk(join(d, n)) : [join(d, n)]));
const size = files => files.reduce((a, f) => { const b = readFileSync(f); return { raw: a.raw + b.length, gzip: a.gzip + gzipSync(b).length, files: a.files + 1 }; }, { raw: 0, gzip: 0, files: 0 });

const engine = walk(join(web, "engine")).filter(f => f.endsWith(".js"));
const vendor = walk(join(web, "vendor", "open-bot-avatar")).filter(f => f.endsWith(".js"));
const material = vendor.filter(f => /dom\/(materials\/(glass|fluffy)|glass\/|fluffy\/)/.test(f));
const flat = vendor.filter(f => !material.includes(f));
const page = [join(web, "face.css"), join(web, "companion.html"), join(web, "companion.js"), join(web, "companion.css"), join(web, "theme.js")];

const report = {
  engine: size(engine),
  rendererFlat: size(flat),
  rendererMaterials: size(material),
  companionPage: size(page),
  everythingFlat: size([...engine, ...flat]),
  everything: size([...engine, ...vendor]),
};
if (process.argv.includes("--json")) console.log(JSON.stringify(report, null, 2));
else for (const [k, v] of Object.entries(report)) console.log(`${k.padEnd(18)} ${String(v.files).padStart(3)} files  ${String(v.raw).padStart(8)} B  ${String(v.gzip).padStart(7)} B gzip`);
void relative;
