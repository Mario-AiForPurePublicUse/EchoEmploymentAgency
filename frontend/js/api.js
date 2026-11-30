/* One place that talks to the server. Errors carry the server's own plain-English message so the screen can show it.
   Pass `key` (from newKey) to make an action run once even if it is sent twice. */
export async function api(path, { method = "GET", body, key } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (key) headers["Idempotency-Key"] = key;
  let res;
  try {
    res = await fetch("/api" + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch (err) {
    window.dispatchEvent(new Event("echo:offline"));
    throw new Error(`Cannot reach the Echo server (${err.message}). Is it still running?`);
  }
  window.dispatchEvent(new Event("echo:online"));
  let data = null;
  try { data = await res.json(); } catch (_) { /* an empty answer is fine */ }
  if (res.status === 401 && path !== "/login") window.dispatchEvent(new Event("echo:signedout"));   // the session ended
  if (!res.ok) throw new Error((data && data.detail) || `The server answered ${res.status} ${res.statusText}.`);
  return data;
}
