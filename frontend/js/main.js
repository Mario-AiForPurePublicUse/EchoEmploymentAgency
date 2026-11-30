import { api } from "./api.js";
import { forgetThisSession } from "./session.js";
import { loadPeople } from "./state.js";
import { applyAppearance, esc, toast } from "./util.js";

applyAppearance();
import { renderShell, route, startPulse } from "./shell.js";

const root = document.getElementById("root");
const MARK = `<span class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 5h9M8 12h7M8 19h9M8 5v14"/></svg></span>`;

/* The session ended (it expired, or it was signed out elsewhere): go back to the Sign In screen. */
let leaving = false;
window.addEventListener("echo:signedout", async () => { if (!leaving) { leaving = true; await forgetThisSession(); location.reload(); } });
window.addEventListener("echo:outdated", () => { if (!leaving) { leaving = true; setTimeout(() => location.reload(), 600); } });

async function start() {
  await loadPeople();
  renderShell();
  window.addEventListener("hashchange", route);
  /* a profile was edited: draw the screen again so the new name, picture or title shows everywhere */
  window.addEventListener("echo:people-changed", () => { renderShell(); route(); });
  await route();
  startPulse();
}

function showSignIn() {
  root.innerHTML = `<main class="signin"><form class="pc" id="siForm" novalidate>
      <div class="brand">${MARK}<div>Echo Employment Agency</div></div>
      <h1>Sign In</h1>
      <label class="field">Email or Name<input id="siLogin" autocomplete="username" autocapitalize="none" spellcheck="false" required></label>
      <label class="field">Password<input id="siPassword" type="password" autocomplete="current-password" required></label>
      <p class="formerr" id="siError" role="alert" hidden></p>
      <div class="acts"><button class="btn" id="siGo" type="submit">Sign In</button></div></form></main>`;
  const login = document.getElementById("siLogin"), password = document.getElementById("siPassword"), error = document.getElementById("siError");
  login.focus();
  document.getElementById("siForm").onsubmit = async e => {
    e.preventDefault();
    const go = document.getElementById("siGo");
    error.hidden = true;
    go.disabled = true;
    try {
      await api("/login", { method: "POST", body: { login: login.value, password: password.value } });
      await start();
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      password.value = "";
      password.focus();
      go.disabled = false;
    }
  };
}

async function boot() {
  let session;
  try {
    session = await api("/session");
  } catch (err) {
    root.innerHTML = `<div class="boot"><h1>Echo Employment Agency</h1><p>${esc(err.message)}</p></div>`;
    return;
  }
  if (session.authenticated) await start(); else showSignIn();
}

/* The installable app. A service worker keeps only the page's own files so it opens offline and says so; it never touches /api. It needs HTTPS (or localhost):
   over plain http on a Tailscale address the browser refuses it, and Echo simply works as a normal page. */
async function installable() {
  if (!("serviceWorker" in navigator) || !(location.protocol === "https:" || location.hostname === "localhost")) return;
  try {
    const v = await api("/version");
    const reg = await navigator.serviceWorker.register(`sw.js?v=${encodeURIComponent(v.build)}`);
    reg.addEventListener("updatefound", () => {
      const next = reg.installing;
      next?.addEventListener("statechange", () => { if (next.state === "installed" && navigator.serviceWorker.controller) toast("Echo was updated. Reload this page to use the new version.", 12000); });
    });
  } catch (_) { /* Echo works without it */ }
}

boot();
installable();
