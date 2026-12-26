// Thin client for both services. Paths go through the nginx prefixes /api/control and /api/data.
const CONTROL = "/api/control";
const DATA = "/api/data";

async function call(base, path, { method = "GET", token, body } = {}) {
  const headers = { Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`${base}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  return { ok: response.ok, status: response.status, data };
}

export const control = {
  login: (user_id) => call(CONTROL, "/v1/auth/login", { method: "POST", body: { user_id } }),
  agents: (token) => call(CONTROL, "/v1/agents", { token }),
  runs: (token) => call(CONTROL, "/v1/runs?limit=50", { token }),
  trace: (token, runId) => call(CONTROL, `/v1/runs/${runId}/trace`, { token }),
  cancel: (token, runId) => call(CONTROL, `/v1/runs/${runId}/cancel`, { method: "POST", token }),
  reviews: (token, status) => call(CONTROL, `/v1/reviews${status ? `?status=${status}` : ""}`, { token }),
  decide: (token, runId, decision, note) =>
    call(CONTROL, `/v1/reviews/${runId}/decision`, { method: "POST", token, body: { decision, note } }),
  audit: (token) => call(CONTROL, "/v1/audit/events?limit=100", { token }),
  openapi: () => call(CONTROL, "/openapi.json"),
};

export const data = {
  claims: (token) => call(DATA, "/v1/claims", { token }),
  documents: (token) => call(DATA, "/v1/documents", { token }),
  investigate: (token, body) => call(DATA, "/v1/investigations", { method: "POST", token, body }),
  status: () => call(DATA, "/v1/status"),
  ingest: (token) => call(DATA, "/v1/ingest", { method: "POST", token }),
  openapi: () => call(DATA, "/openapi.json"),
};
