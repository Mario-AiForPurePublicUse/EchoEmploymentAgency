/* One place that talks to the server. Errors carry the server's own message so the screen can show it. */
export async function api(path, { method = "GET", body } = {}) {
  let res;
  try {
    res = await fetch("/api" + path, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    throw new Error(`Cannot reach the Echo server (${err.message}). Is it still running?`);
  }
  let data = null;
  try { data = await res.json(); } catch (_) { /* an empty answer is fine */ }
  if (!res.ok) throw new Error((data && data.detail) || `The server answered ${res.status} ${res.statusText}.`);
  return data;
}
