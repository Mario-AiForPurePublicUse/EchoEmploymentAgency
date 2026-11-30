# Frontend

The interface. Plain HTML, CSS and JavaScript modules, served by the backend. There is no build step.

```
index.html          the page (applies the saved Light or Dark choice before the first paint)
css/app.css         tokens, light and dark, the shell and the screens from earlier versions
css/screens.css     Usage, Help, Update Log, announcements, Support, External Agents, forms, and the motion system
css/rooms.css       Chat Rooms, the Thinking and Meetings tabs, and the call screen
js/main.js          starts the app: the sign-in screen, then the shell
js/shell.js         the menu with ten tabs, the Autopilot switch, the appearance button, the router
js/api.js           the one place that calls the server; a 401 returns to the sign-in screen
js/state.js         who is in the organization, the round pictures, what the account may do
js/util.js          helpers: escaping, dates, request keys, appearance
js/room.js          a room: header, Call button, Chat, Thinking and Meetings tabs
js/thread.js        a conversation: messages, receipts, the box to write in
js/thinking.js      the Thinking tab
js/meeting.js       meeting notes review and the Meetings tab
js/call.js          the call screen: tiles, controls, transcript, people, consent
js/voice.js         browser speech recognition and speech synthesis, and barge-in
js/chat.js          Chat Rooms; js/groups.js: group dialogs
js/support.js       Support; js/external.js: External Agents (AiNanban) on Organization
js/home.js, announce.js, board.js, tasks.js, org.js, usage.js, settings.js, help.js, updates.js
js/profile.js, people.js, drawer.js, dialog.js, attention.js
```

Start it by double-clicking `Echo.command` (Mac) or `Echo.bat` (Windows) in the repository folder; it opens http://127.0.0.1:8770.

Rules the screens follow:

- Status and priority are separate. A colour is never the only way to tell a status.
- Every control can be reached and used with the keyboard, and has a visible focus ring.
- Text sizes follow the browser's setting. Light, Dark or System, chosen by the person.
- Motion is brief and is switched off when the system asks for reduced motion. Blur is used only when the system allows transparency.
- Anything that can fail shows the server's own message.
- Every action that creates something sends a request key, so a double click does it once.
- Text that came from outside (customers, emails, meetings) is always escaped and shown, never interpreted.
