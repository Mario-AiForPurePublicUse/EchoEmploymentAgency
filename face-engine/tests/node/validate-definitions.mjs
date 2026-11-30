// Reads a JSON array of character definitions on stdin and checks each one with the vendored upstream validateAvatar and renderAvatarSvg, the same code the browser runs.
// Prints {"results":[{"ok":bool,"errors":[...],"svg":bool}...]}. Used by tests/unit/test_face.py to prove Echo's Python checker never accepts what the renderer refuses.
import { readFileSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { dirname, join } from 'node:path';

const vendor = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'web', 'vendor', 'open-bot-avatar');
const { validateAvatar } = await import(pathToFileURL(join(vendor, 'validate.js')).href);
const { renderAvatarSvg } = await import(pathToFileURL(join(vendor, 'render.js')).href);

const definitions = JSON.parse(readFileSync(0, 'utf8'));
const results = definitions.map((d) => {
  const v = validateAvatar(d);
  let svg = false;
  if (v.ok) {
    try { svg = typeof renderAvatarSvg(d, {}) === 'string'; } catch (e) { return { ok: false, errors: [`render: ${e.message}`], svg: false }; }
  }
  return { ok: v.ok, errors: v.ok ? [] : v.errors, svg };
});
process.stdout.write(JSON.stringify({ results }));
