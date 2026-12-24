// The one way the interface talks to the server. Every failure becomes an Error with words to show.

export class ApiError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

const HEADER = { "X-Requested-With": "starting-line" };

export async function api(method, path, body, opts = {}) {
  const init = { method, headers: { ...HEADER }, credentials: "same-origin" };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
  if (opts.keepalive) init.keepalive = true;
  let res;
  try { res = await fetch("/api" + path, init); }
  catch (e) { throw new ApiError(0, "unreachable", "The server could not be reached. Check your connection and try again."); }
  let data = null;
  const type = res.headers.get("content-type") || "";
  if (type.includes("json")) { try { data = await res.json(); } catch (e) { data = null; } }
  else if (opts.text) data = await res.text();
  if (!res.ok) {
    const err = data && data.error ? data.error : {};
    const error = new ApiError(res.status, err.code || "error", err.message || `The server answered with an error (${res.status}) and did not say why.`);
    if (res.status === 401 && err.code === "not_signed_in") window.dispatchEvent(new CustomEvent("sl-signed-out"));
    throw error;
  }
  return data;
}

export const get = (path, opts) => api("GET", path, undefined, opts);
export const put = (path, body, opts) => api("PUT", path, body, opts);
export const post = (path, body, opts) => api("POST", path, body, opts);
export const patch = (path, body) => api("PATCH", path, body);
export const del = (path, body) => api("DELETE", path, body);
