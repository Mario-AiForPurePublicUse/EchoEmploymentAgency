import { loadPeople } from "./state.js";
import { esc } from "./util.js";
import { renderShell, route, startPulse } from "./shell.js";

async function boot() {
  try {
    await loadPeople();
  } catch (err) {
    document.getElementById("root").innerHTML = `<div class="boot"><h1>Echo Employment Agency</h1><p>${esc(err.message)}</p></div>`;
    return;
  }
  renderShell();
  window.addEventListener("hashchange", route);
  await route();
  startPulse();
}

boot();
