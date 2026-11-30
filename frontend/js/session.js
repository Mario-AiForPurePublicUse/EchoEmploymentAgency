/* What a browser keeps about this signed-in session on this device: the saved copies of the page's files and what the page remembered. Called when a session ends and when the
   page is found to be out of date. It only ever deletes: the page never writes an answer from the server into Cache Storage (the service worker keeps static files, nothing else). The Appearance choice stays: it is a taste, not data. */
export async function forgetThisSession() {
  try { Object.keys(localStorage).filter(k => k.startsWith("eea.") && k !== "eea.appearance").forEach(k => localStorage.removeItem(k)); } catch (_) { /* no storage */ }
  try { sessionStorage.clear(); } catch (_) { /* no storage */ }
  try { if (window.caches) await Promise.all((await caches.keys()).filter(n => n.startsWith("echo-")).map(n => caches.delete(n))); } catch (_) { /* no cache storage */ }
  try { const reg = await navigator.serviceWorker?.getRegistration(); await reg?.update(); } catch (_) { /* no service worker */ }
}


