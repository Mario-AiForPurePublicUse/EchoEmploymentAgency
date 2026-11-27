import { S } from "./state.js";
import { $, $$, esc, store } from "./util.js";

const IMPLEMENTED = [
  "Sign in and out with your own password, with sessions you can see and end, and a password you can change.",
  "Home: what needs you, the announcement board, how work stands and what just happened.",
  "The Board Room, and Chat Rooms with a direct message for everyone in the organization and group chats of up to 10 people that can be archived.",
  "A chat room made for every call, kept after the call ends.",
  "A Thinking tab in every room, showing what the platform has recorded about what each agent is doing.",
  "Calls from any room: tiles for everyone, invite agents, mic, camera and screen sharing on your own screen, and the call's chat.",
  "Tasks with unique IDs, a review step before completion, sub tasks and a full history.",
  "The organization chart, with profiles you can change completely, including an agent's.",
  "Adding agents on the platform, with automatic onboarding and tasks for the team to fine-tune them.",
  "Promotions, and an announcement board everyone can praise.",
  "Usage by agent, and choosing which Claude model each agent runs on.",
  "An Autopilot switch, with a record of who changed it and when.",
  "The organization levels and the platform roles, created and ready to be described.",
  "Memory, approvals decided once, logs that can only be added to, and requests that run once when sent twice.",
  "Voice meetings: your microphone with browser speech recognition, a live transcript kept only while everyone agrees, agent voices from their profiles, and a coordinator that decides who may speak.",
  "Meeting notes you review before they are final, and a history of meetings in each room.",
  "Support: one ticket system for the support mailbox and AiNanban, replies sent only after you approve them, and feature requests that need your approval to be built and a separate one to be released.",
  "AiNanban as a linked external agent with its own sign-in, scoped and revocable access, and a connection status.",
  "Light, Dark or System appearance.",
  "Running on macOS and Windows, and listening on the Tailscale network only.",
];
const PLACEHOLDERS = [
  "Every agent's intelligence. No model is connected, so nothing replies, no agent joins a call, Autopilot starts no work and Usage stays at zero until one is.",
  "Sound, video and screens in a call. They stay on your own device. Several people talking to each other needs a self-hosted audio server (LiveKit), which is not installed.",
  "Local speech recognition and local voices. The browser's own are used.",
  "The support mailbox. It is not connected until its credentials are set (docs/integrations/support-mailbox.md). The Gmail connector has been tested only against a fake transport.",
  "AiNanban's side of the link. The iPhone app does not call Echo yet; the API was tested with requests that stand in for it.",
  "What each organization level may do, and what the User, Moderator and Super User roles may do beyond promoting (Super User). Not described yet.",
  "Local models stored on the NAS. Only Claude models can be chosen for now.",
  "Memories added automatically from conversations. For now they are added by hand, and onboarding adds a briefing to a new agent.",
  "Approval requests sent by agents. The approving works; the first request here is sample content.",
  "A bonus or reward with a promotion. A promotion is announced and can be praised, nothing more.",
  "Infrastructure settings.",
  "The sample tasks, messages, usage and activity you see until you start with ECHO_SAMPLE=0.",
];

const section = (id, title, body, open = false) => `<details class="hsec" id="h-${id}" ${open ? "open" : ""}><summary><span>${esc(title)}</span></summary><div class="hbody">${body}</div></details>`;
const list = items => `<ul class="plain">${items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>`;
const not = `<span class="muted">Not described yet.</span>`;

/* Help: how everything works, the levels and roles, and what is real and what is not connected yet. */
export async function mount(host) {
  const v = S.vocab, mgr = S.byId.get(S.manager)?.name || "The project manager";
  host.innerHTML = `<section class="help"><div class="th"><div><h1>Help</h1><p class="lede">How Echo works, who can do what, and what is real and what is not connected yet.</p></div>
      <div class="acts nomargin"><button class="btn quiet" id="hOpen" type="button">Expand All</button><button class="btn quiet" id="hShut" type="button">Collapse All</button></div></div>
    ${section("around", "Getting Around", `<dl class="facts wide">
      <dt>Home</dt><dd>What needs you, the announcement board, how work stands and what just happened.</dd>
      <dt>The Board Room</dt><dd>Your private, persistent conversation with ${esc(mgr)}, with what needs you on the table beside it.</dd>
      <dt>Chat Rooms</dt><dd>A direct message with everyone, group chats you start, and the chat room made for each call.</dd>
      <dt>Tasks</dt><dd>Requested, Active, Blocked, In Review and Completed, with unique IDs.</dd>
      <dt>Organization</dt><dd>The chart, every profile, adding agents and promoting people.</dd>
      <dt>Support</dt><dd>Tickets from the support mailbox and AiNanban, replies you approve, and feature requests.</dd>
      <dt>Usage</dt><dd>Which agent uses the most, and which model each runs on.</dd>
      <dt>Settings</dt><dd>Your account, sessions, permissions, models, preferences and the logs.</dd>
      <dt>Update Log</dt><dd>Every version and what changed, newest first.</dd></dl>`, true)}
    ${section("rooms", "Chat Rooms, Thinking and Calls", `
      <h3>Rooms</h3>${list(["A direct message exists with everyone in the organization. Your direct message with " + mgr + " is your Board Room.",
        "A group chat has a name and 2 to 10 people, counting you. You can add people later and archive it: an archived group can be read but not written in, and can be restored.",
        "Everything said in a room is kept, and a private room can only be opened by the people in it."])}
      <h3>Thinking</h3><p>Every room has a Chat tab and a Thinking tab. Thinking shows what each agent in the room is doing about it, one step at a time. It shows only what has really been recorded. With no model connected it says so and shows the platform's own record, such as a message received and left waiting.</p>
      <h3>Calls</h3>${list(["Press Call in any room. The agents in the room are invited, and you can invite others from People.",
        "Each call gets its own chat room, kept after the call ends and listed under Calls.",
        "Mic, Camera and Share show your own microphone, camera and screen on your screen. They are not sent anywhere yet.",
        "An invited agent joins only when something answers for it. With no model connected it stays on Invited.",
        "The call ends when you leave, or when no one is connected any more.",
        "Browsers allow the microphone, camera and screen only on https or on the computer's own address (127.0.0.1). Over a plain http tailnet address the buttons explain this."])}`)}
    ${section("voice", "Voice Meetings", `
      ${list(["Press Call in a room, or Voice Call on an agent's profile. Every call is a meeting with its own chat, transcript panel and notes.",
        "Turn on your microphone and speak. Your browser turns speech into text, and agents in the call get it. In Chrome that audio goes to Google's service. Echo never records or stores audio.",
        "A written transcript is kept only while everyone in the call has agreed. The header says if it is On, Off, or who it is waiting for. It is removed after 30 days; notes stay.",
        "One agent speaks at a time. If you start talking, the agent stops at once. An agent speaks when named, or when Claude Krish takes a question to the room. Agents never answer each other in a loop.",
        "Each agent's tile shows what it is doing: Listening, Preparing a response, Speaking, Working on a request, Waiting, Muted or Disconnected. The hand asks for its attention.",
        "After the call, review the notes. Anything proposed is only a proposal until you confirm it, and a task is made only when you create it. Approvals still wait for you on Home.",
        "Voices are set on an agent's profile and are separate from its model. Nothing answers until a model is connected."])}`)}
    ${section("support", "Support and AiNanban", `
      ${list(["Support has one queue for email and for AiNanban. A message is stored once, whichever way it arrives, and replies join their ticket.",
        "Nothing is sent until you approve the draft. What customers write is untrusted text: it is shown, never acted on.",
        "A feature request moves Submitted, Under Analysis, Awaiting Human Approval, Approved or Rejected, Development, Testing, Awaiting Release Approval, Released. Development needs your approval, and release a second one. Echo never commits, pushes or deploys.",
        "AiNanban appears under Organization as an external agent. Link it with a one-time code. It signs in with its own token on top of Tailscale, sees only its own tickets, and can be revoked at once.",
        "Every Echo agent is linked with the support mailbox support@aiforpurepublicuse.ai. The mailbox is not connected until its credentials are set; the Support screen says so."])}`)}
    ${section("levels", "Organization Levels", `<p>Where someone sits in the organization, from the top. A level describes position only: it never changes what an account may do in this program. What each level may do will be described later.</p>
      <table class="htable"><thead><tr><th>#</th><th>Level</th><th>What it may do</th></tr></thead><tbody>${v.levels.map(l => `<tr><td>${l.number}</td><td><b>${esc(l.name)}</b></td>
        <td>${l.abilities.length ? list(l.abilities) : not}</td></tr>`).join("")}</tbody></table>`)}
    ${section("roles", "Platform Roles", `<p>What an account may do in this program. This is separate from the organization level. Only Krish's account exists today, as Administrator.</p>
      <table class="htable"><thead><tr><th>Role</th><th>What it may do</th></tr></thead><tbody>${v.roles.map(r => `<tr><td><b>${esc(r.label)}</b></td><td>${r.can.length ? list(r.can) : not}${r.id === "moderator" ? `<p class="muted small">Moderates conversations once described.</p>` : ""}</td></tr>`).join("")}</tbody></table>`)}
    ${section("promotions", "Promotions and the Announcement Board", list(["An Administrator or a Super User can promote someone to a higher level from their profile. Nobody can promote themselves, and there is one Owner.",
      "A promotion changes the level, is written to the activity and decision logs, and is posted on the announcement board on Home, where everyone can see it.",
      "Anyone can praise a promotion, once, and take the praise back. You cannot praise your own."]))}
    ${section("agents", "Adding Agents and Onboarding", `<p>An Administrator adds an agent from Organization. Onboarding starts straight away.</p>
      <h3>Automatic</h3><p>Every new agent starts with these abilities:</p>${list(v.base_abilities)}
      ${list(["A briefing about the organization is written into its memory: who owns it, who is in it, who reports to whom, its own place, the levels, how tasks move and what needs approval.", "It starts Offline, because nothing runs it until a model is connected."])}
      <h3>Then the team</h3>${list(["An onboarding task and three sub tasks are opened for its manager, reviewed by Krish: bring the agent up to date, give it its abilities, and check it can do its job.",
        "Abilities are edited on the agent's profile, and its model on the Usage screen."])}`)}
    ${section("autopilot", "Autopilot", list(["The Autopilot switch in the menu lets the agents work on their own when it is on, and wait to be asked when it is off.",
      "Autopilot never lifts an approval: a sensitive action still waits for Krish.", "Who turned it on or off, and when, is kept in the logs.",
      "With no model connected it starts no work, and the switch says so."]))}
    ${section("approvals", "Approvals", `<p>Before an agent does any of these, it has to ask Krish. An approval is decided once, and an approved action can be carried out once.</p>${list(Object.values(v.sensitive_actions))}`)}
    ${section("works", "What Works Now", list(IMPLEMENTED))}
    ${section("not", "Not Built or Not Connected Yet", `<div class="placeholder">${list(PLACEHOLDERS)}</div>`, true)}</section>`;

  const all = open => $$(".hsec", host).forEach(d => { d.open = open; });
  $("#hOpen", host).onclick = () => all(true);
  $("#hShut", host).onclick = () => all(false);
  host.addEventListener("toggle", e => { if (e.target.matches?.(".hsec")) store.set("help." + e.target.id, e.target.open ? "1" : "0"); }, true);
  $$(".hsec", host).forEach(d => { const saved = store.get("help." + d.id); if (saved !== null) d.open = saved === "1"; });
  return { destroy() {} };
}
