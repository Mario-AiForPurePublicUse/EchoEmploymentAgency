/*
 * Audio between the people in a call: one encrypted browser-to-browser connection (WebRTC) to each other person, set up through Echo's signalling WebSocket.
 * The audio never passes through Echo. Echo only relays the offers, answers and network candidates, and checks who may send them (see api/routes/signalling.py).
 *
 * What it does:
 * - opens the signalling socket with the sign-in cookie, asks Echo for the network servers (STUN/TURN) it may use, and makes a connection to each person already in the call
 *   and to each who joins later;
 * - uses "perfect negotiation", so two people who start at once do not clash: the one whose id sorts later yields;
 * - sends your microphone to everyone once you switch it on (setMic), and stops when you switch it off, without renegotiating from scratch;
 * - plays what comes in, and reports each person's level so the call screen can show who is speaking;
 * - when the socket drops it reconnects with growing pauses; when Echo closes it on purpose (you left, were removed, signed out or were suspended) it stops and says why;
 * - closes everything when the call ends or you leave.
 * Agents are not connected this way: an employee's voice is played from its profile on each person's own device.
 */
export function connectAudio({ callId, me, onLevel = () => {}, onState = () => {}, onPeers = () => {} }) {
  const peers = new Map();          // person id -> { pc, polite, makingOffer, ignoreOffer, audio, analyser, level }
  let ws = null, closed = false, mic = null, ice = [], retry = 0, timer = null, audioCtx = null;
  const sink = document.createElement("div");
  sink.hidden = true;
  document.body.appendChild(sink);
  const state = (s, detail = "") => onState({ state: s, detail });
  const send = (type, to, payload) => ws?.readyState === 1 && ws.send(JSON.stringify({ type, to, payload }));

  function meter(id, stream) {
    try {
      audioCtx ||= new AudioContext();
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 512;
      audioCtx.createMediaStreamSource(stream).connect(analyser);
      const data = new Uint8Array(analyser.fftSize);
      const p = peers.get(id);
      p.analyser = () => { analyser.getByteTimeDomainData(data); let peak = 0; for (const v of data) peak = Math.max(peak, Math.abs(v - 128)); return Math.min(1, peak / 70); };
    } catch (_) { /* no level, the audio still plays */ }
  }
  const levels = setInterval(() => peers.forEach((p, id) => { if (p.analyser) { p.level = p.analyser(); onLevel(id, p.level); } }), 120);

  function open(id) {
    if (peers.has(id)) return peers.get(id);
    const pc = new RTCPeerConnection({ iceServers: ice });
    const p = { pc, polite: me > id, makingOffer: false, ignoreOffer: false, sender: null, level: 0, analyser: null };
    peers.set(id, p);
    const tx = pc.addTransceiver("audio", { direction: "sendrecv" });         // a slot for our microphone, and for theirs
    p.sender = tx.sender;
    if (mic) p.sender.replaceTrack(mic.getAudioTracks()[0] || null);
    pc.ontrack = ev => {
      const audio = new Audio();
      audio.autoplay = true;
      audio.srcObject = ev.streams[0] || new MediaStream([ev.track]);
      sink.appendChild(audio);
      p.audio = audio;
      audio.play().catch(() => state("blocked", "The browser is waiting for a click before it plays call audio."));
      meter(id, audio.srcObject);
    };
    pc.onicecandidate = ev => ev.candidate && send("candidate", id, { candidate: ev.candidate });
    pc.onnegotiationneeded = async () => {
      try { p.makingOffer = true; await pc.setLocalDescription(); send("offer", id, { description: pc.localDescription }); }
      catch (err) { state("error", `Could not start the connection to ${id}: ${err.name}: ${err.message}`); }
      finally { p.makingOffer = false; }
    };
    pc.onconnectionstatechange = () => { onPeers(snapshot()); if (pc.connectionState === "failed") pc.restartIce(); };
    return p;
  }

  async function handle(msg) {
    if (msg.type === "welcome") { state("connected"); retry = 0; msg.peers.forEach(open); onPeers(snapshot()); return; }
    if (msg.type === "peer-joined") { open(msg.person); onPeers(snapshot()); return; }
    if (msg.type === "peer-left") { drop(msg.person); onPeers(snapshot()); return; }
    if (msg.type === "error") { state("error", msg.detail); return; }
    const p = open(msg.from), pc = p.pc;
    if (msg.type === "bye") { drop(msg.from); return; }
    try {
      if (msg.type === "offer" || msg.type === "answer") {
        const collision = msg.type === "offer" && (p.makingOffer || pc.signalingState !== "stable");
        p.ignoreOffer = !p.polite && collision;
        if (p.ignoreOffer) return;
        await pc.setRemoteDescription(msg.payload.description);
        if (msg.type === "offer") { await pc.setLocalDescription(); send("answer", msg.from, { description: pc.localDescription }); }
      } else if (msg.type === "candidate") {
        try { await pc.addIceCandidate(msg.payload.candidate); } catch (err) { if (!p.ignoreOffer) throw err; }
      }
    } catch (err) { state("error", `${msg.type} from ${msg.from}: ${err.name}: ${err.message}`); }
  }

  function drop(id) {
    const p = peers.get(id);
    if (!p) return;
    p.pc.close();
    p.audio?.remove();
    peers.delete(id);
    onLevel(id, 0);
  }
  const snapshot = () => [...peers].map(([id, p]) => ({ id, connection: p.pc.connectionState, ice: p.pc.iceConnectionState, level: p.level }));

  async function connect() {
    if (closed) return;
    try { ice = (await (await fetch(`/api/calls/${callId}/ice`, { credentials: "same-origin" })).json()).iceServers || []; } catch (_) { ice = []; }
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/calls/${callId}/signal`);
    ws.onmessage = ev => { try { handle(JSON.parse(ev.data)); } catch (_) { /* a message that is not ours */ } };
    ws.onclose = ev => {
      if (closed) return;
      const final = /not in the call|session ended|call ended|origin|sign in/.test(ev.reason || "");
      if (final) { state("closed", ev.reason); peers.forEach((_, id) => drop(id)); return; }
      state("reconnecting", ev.reason || "the connection to Echo dropped");
      timer = setTimeout(connect, Math.min(8000, 500 * 2 ** retry++));
    };
  }

  connect();
  return {
    /** Your microphone, or null to stop sending. */
    setMic(stream) {
      mic = stream;
      const track = stream?.getAudioTracks()[0] || null;
      peers.forEach(p => p.sender?.replaceTrack(track));
    },
    peers: snapshot,
    /** The audio each person is sending you, for checking what arrives. */
    streams: () => Object.fromEntries([...peers].filter(([, p]) => p.audio?.srcObject).map(([id, p]) => [id, p.audio.srcObject])),
    /** Bytes received from each person so far, from the browser's own statistics: proof that audio is really arriving, not just that a connection exists. */
    async received() {
      const out = {};
      for (const [id, p] of peers) {
        let bytes = 0, energy = 0;
        (await p.pc.getStats()).forEach(r => { if (r.type === "inbound-rtp" && r.kind === "audio") { bytes += r.bytesReceived || 0; energy += r.totalAudioEnergy || 0; } });
        out[id] = { bytes, energy };
      }
      return out;
    },
    close() {
      closed = true;
      clearTimeout(timer);
      clearInterval(levels);
      peers.forEach((p, id) => { send("bye", id, {}); drop(id); });
      ws?.close();
      sink.remove();
      audioCtx?.close();
    },
  };
}
