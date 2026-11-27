# Frontend

The interface for Claude Krish and his team. Plain HTML, CSS and JavaScript modules, served by the backend. There is no build step.

```
index.html        the page, and the places a dialog and a message appear
css/app.css       every style
js/main.js        starts the app
js/shell.js       the sidebar, the screen router and the badge for decisions
js/api.js         the one place that calls the server
js/state.js       who is on the team, and the round pictures
js/thread.js      a conversation: messages, receipts and the box to write in
js/board.js       The Board Room and On the Table
js/chat.js        The Chat Room
js/members.js     who is in a chat, and starting a group chat
js/tickets.js     Tickets, the ticket page and the decision cards
js/usage.js       Usage: models and history
js/help.js        Help and the update log
```

Start it with `scripts/start.sh` from the repository root and open http://127.0.0.1:8770.

Rules the screens follow:

- Status and priority are separate. A colour is never the only way to tell a status.
- Every control can be reached and used with the keyboard, and has a visible focus ring.
- Motion is brief and is switched off when the system asks for reduced motion.
- Anything that can fail shows the server's own message.
