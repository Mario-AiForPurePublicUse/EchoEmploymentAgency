/*
 * The companion page's decisions, with no browser in them so they can be tested: what a demonstration reply says, whether a local model address is acceptable, what to ask a local
 * model, and when each burst of synthetic audio sounds.
 *
 * The replies here are written by fixed rules. They are not an AI model and the page says so; they exist so a face can be shown, tried and tested without any intelligence connected.
 */
const clip = (text, n) => (text.length > n ? `${text.slice(0, n - 1).trimEnd()}…` : text);

const RULES = [
  [/\b(hello|hi|hey|good (morning|afternoon|evening))\b/i, name => ({ tag: "greeting", text: `Hello. I'm ${name}. This page is a demonstration of my face, and my replies come from fixed rules, not from an AI model.` })],
  [/\b(thank(s| you)|well done|good job|great work)\b/i, () => ({ tag: "thanks", text: "You're welcome. That is a fixed reply.", channels: { positive: true }, holdMs: 2500 })],
  [/\b(approve|approval|permission|sign[- ]?off|allowed)\b/i, () => ({ tag: "approval", text: "I would need a person's approval for that, so I would stop and wait.", then: { exec: "approval" }, holdMs: 5000 })],
  [/\b(error|problem|broken|fail(ed|ure)?|bug|crash(ed)?)\b/i, () => ({ tag: "problem", text: "I would report that as a problem and say exactly what failed.", then: { exec: "problem" }, holdMs: 5000 })],
  [/\b(task|status|progress|working|work on)\b/i, () => ({ tag: "work", text: "In a real meeting I would tell you what I am working on. Here I am only showing how I look while I do.", then: { exec: "working" }, holdMs: 5000 })],
  [/\b(who are you|your name|what are you)\b/i, name => ({ tag: "who", text: `I'm ${name}. This is my face, shown on its own. Nothing here is connected to a model.` })],
];

export function demoReply(input, name) {
  const text = String(input).trim();
  if (!text) throw new Error("There is nothing to reply to: the message is empty.");
  for (const [pattern, make] of RULES) if (pattern.test(text)) return make(name);
  if (text.endsWith("?")) return { tag: "question", text: `That is a question for a real model. I heard you ask: “${clip(text, 80)}”. This is a demonstration reply.` };
  return { tag: "echo", text: `I heard: “${clip(text, 80)}”. This is a demonstration reply written by fixed rules, not by an AI model.` };
}

/* A local model is reached only on this computer: http or https, and only to 127.0.0.1 or localhost, with no credentials in the address. The page's content security policy allows exactly these two. */
export function checkLocalEndpoint(raw) {
  let u;
  try { u = new URL(String(raw).trim()); } catch (_) { return { ok: false, reason: "That is not a web address. Use something like http://127.0.0.1:11434" }; }
  if (u.protocol !== "http:" && u.protocol !== "https:") return { ok: false, reason: `Only http and https addresses are accepted, not ${u.protocol}` };
  if (!["127.0.0.1", "localhost"].includes(u.hostname)) return { ok: false, reason: `Only this computer is accepted (127.0.0.1 or localhost), not ${u.hostname}. Echo does not send anything to another computer from this page.` };
  if (u.username || u.password) return { ok: false, reason: "An address with a user name or password in it is not accepted." };
  return { ok: true, base: `${u.protocol}//${u.host}`, reason: "" };
}

const SYSTEM = name => `You are standing in for ${name} in a demonstration of an animated face. Answer in at most two short plain sentences.`;

/* What to send to a local model. `kind` is "ollama" or "openai" (llama.cpp, LM Studio and others speak this one). */
export function modelRequest(kind, base, model, text, name) {
  const messages = [{ role: "system", content: SYSTEM(name) }, { role: "user", content: text }];
  if (kind === "ollama") return { url: `${base}/api/chat`, init: { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model, messages, stream: false }) } };
  if (kind === "openai") return { url: `${base}/v1/chat/completions`, init: { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model, messages, stream: false, max_tokens: 120 }) } };
  throw new Error(`“${kind}” is not a kind of local model server. Use ollama or openai.`);
}

export function modelAnswer(kind, json) {
  const text = kind === "ollama" ? json?.message?.content : json?.choices?.[0]?.message?.content;
  if (typeof text !== "string" || !text.trim()) throw new Error(`The local model's answer had no text in it (${JSON.stringify(json).slice(0, 160)}).`);
  return clip(text.trim().replace(/\s+/g, " "), 400);
}

/* When each burst of the synthetic voice sounds: one burst per word, as long as the word, with a short gap. A sentence's last word is lower and longer. Nothing here is speech; it is a
   sequence of tones whose loudness and rhythm follow the text, for trying a face with audio that needs no recording and no voice. */
export function syntheticSchedule(text) {
  const words = String(text).split(/\s+/).filter(Boolean);
  let t = 0.05;
  const bursts = words.map((w, i) => {
    const last = /[.!?]$/.test(w), len = w.replace(/[^\p{L}\p{N}]/gu, "").length || 1;
    let h = 0;
    for (const ch of w) h = (h * 31 + ch.codePointAt(0)) >>> 0;
    const burst = { at: t, dur: Math.min(0.5, 0.09 + 0.035 * len + (last ? 0.12 : 0)), hz: (last ? 118 : 150) + (h % 70), gain: 0.55 + 0.4 * ((h >>> 8) % 100) / 100 };
    t += burst.dur + (/[,;:]$/.test(w) ? 0.16 : last ? 0.3 : 0.05);
    return burst;
  });
  return { bursts, seconds: t };
}
