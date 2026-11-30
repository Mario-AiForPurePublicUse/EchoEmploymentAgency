/*
 * The browser's side of voice: it listens to your microphone, turns speech into text, and speaks an agent's words aloud.
 * Both use what the browser already has, so nothing is installed and nothing is paid for.
 *
 * Be aware: in Chrome, speech recognition sends the audio to the browser vendor's service to be turned into text. Echo never records or stores audio.
 * Anything an agent says arrives as text, and is spoken here, in the voice set on the agent's profile.
 */
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

export const canListen = () => !!Recognition;
export const canSpeak = () => "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
export const voices = () => (canSpeak() ? speechSynthesis.getVoices() : []);

const PITCH = { neutral: 1, warm: 0.95, formal: 0.9, energetic: 1.15 };

/* Say something in a voice profile ({voice, language, speed, tone}). Returns the utterance so the caller can follow it. */
export function speak(text, profile, { onStart, onEnd, onError, onBoundary } = {}) {
  if (!canSpeak()) { onError?.(new Error("This browser cannot speak aloud.")); return null; }
  const u = new SpeechSynthesisUtterance(text);
  const list = voices();
  const named = profile.voice && list.find(v => v.name === profile.voice);
  const byLang = list.find(v => v.lang.toLowerCase().startsWith((profile.language || "en").toLowerCase().slice(0, 2)));
  if (named || byLang) u.voice = named || byLang;
  u.lang = profile.language || "en-US";
  u.rate = Math.min(2, Math.max(0.5, Number(profile.speed) || 1));
  u.pitch = PITCH[profile.tone] || 1;
  u.onstart = () => onStart?.();
  u.onboundary = e => { if (e.name === "word") onBoundary?.(); };          // not every voice reports words; a face then keeps a steady talking rhythm
  u.onend = () => onEnd?.();
  u.onerror = e => { if (e.error !== "canceled" && e.error !== "interrupted") onError?.(new Error(`Speech failed: ${e.error}`)); else onEnd?.(); };
  speechSynthesis.speak(u);
  return u;
}

export const stopSpeaking = () => { if (canSpeak()) speechSynthesis.cancel(); };

export const preview = (profile, name) => speak(`Hello, I'm ${name}. This is how I sound in a meeting.`, profile);

/*
 * Continuous speech recognition with interim results. It restarts itself when the browser ends a session, until stop() is called.
 * handlers: onInterim(text), onFinal(text), onSpeechStart(), onError(message). The message is the browser's own reason.
 */
export function listen(language, { onInterim, onFinal, onSpeechStart, onError }) {
  if (!Recognition) return null;
  const rec = new Recognition();
  rec.continuous = true;
  rec.interimResults = true;
  rec.lang = language || "en-US";
  let running = false, paused = false, started = false;
  rec.onspeechstart = () => { if (!started) { started = true; onSpeechStart?.(); } };
  rec.onresult = e => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i], text = r[0].transcript.trim();
      if (!started && text) { started = true; onSpeechStart?.(); }
      if (r.isFinal) { if (text) onFinal?.(text); started = false; } else interim += text + " ";
    }
    onInterim?.(interim.trim());
  };
  rec.onerror = e => {
    if (e.error === "no-speech" || e.error === "aborted") return;
    const why = { "not-allowed": "The microphone or speech recognition was blocked for this page.", "service-not-allowed": "This browser does not allow speech recognition here.",
      "network": "Speech recognition could not reach the browser's service.", "audio-capture": "No microphone was found." }[e.error] || `Speech recognition stopped: ${e.error}.`;
    running = false;
    onError?.(why);
  };
  rec.onend = () => { if (running && !paused) { try { rec.start(); } catch (_) { /* already starting */ } } };
  return {
    start() { running = true; paused = false; try { rec.start(); } catch (_) { /* already running */ } },
    stop() { running = false; try { rec.stop(); } catch (_) { /* not running */ } },
    pause() { paused = true; try { rec.stop(); } catch (_) { /* not running */ } },
    resume() { if (running) { paused = false; try { rec.start(); } catch (_) { /* already running */ } } },
  };
}
