# Frontend

The interface for Krish and Claude Krish. Plain HTML, CSS and JavaScript modules, served by the backend. There is no build step.

```
index.html        the page, and the places a dialog, a drawer and a message appear
css/app.css       every style: colours for light and dark, the chart, the five-pane Tasks screen
js/main.js        starts the app: the sign-in screen, then the shell
js/shell.js       the sidebar with five tabs, the router, the attention badge on Home, profile clicks
js/api.js         the one place that calls the server; a 401 returns to the sign-in screen
js/state.js       who is in the organization, the round pictures, what the account may do
js/util.js        small helpers: escaping, dates, request keys
js/dialog.js      dialogs and confirmations
js/drawer.js      the side panel that profiles and tasks open in
js/profile.js     a person's profile, with editing
js/thread.js      a conversation: messages, receipts, the box to write in
js/attention.js   cards for approvals, reviews and blocked work (shared by Home and the Board Room)
js/home.js        Home
js/board.js       The Board Room and On the Table
js/tasks.js       Tasks, the five panes, the task page
js/org.js         Organization
js/settings.js    Settings, including Logs and About with the update log
```

Start it with `scripts/start.sh` from the repository root (Windows: `scripts\start.cmd`) and open http://127.0.0.1:8770.

Rules the screens follow:

- Status and priority are separate. A colour is never the only way to tell a status.
- Every control can be reached and used with the keyboard, and has a visible focus ring.
- Text sizes follow the browser's setting. Light and dark follow the system.
- Motion is brief and is switched off when the system asks for reduced motion. Blur is used only when the system allows transparency.
- Anything that can fail shows the server's own message.
- Every action that creates something sends a request key, so a double click does it once.
