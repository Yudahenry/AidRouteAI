const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export function getOrCreateSessionId() {
  const key = "aidroute_session_id";
  let existing = localStorage.getItem(key);
  if (!existing) {
    existing = `judge-${Math.random().toString(36).slice(2, 10)}`;
    localStorage.setItem(key, existing);
  }
  return existing;
}

async function request(path, options = {}) {
  const sessionId = getOrCreateSessionId();
  const headers = {
    "Content-Type": "application/json",
    "X-Session-ID": sessionId,
    ...(options.headers || {}),
  };

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errData = await res.json();
      detail = errData.detail || detail;
    } catch {
      // ignore parse error
    }
    throw new Error(detail);
  }

  return res.json();
}

export const api = {
  getHealth: () => request("/health"),
  getState: () => request("/v1/state"),
  ingestReport: (source, text) =>
    request("/v1/reports", {
      method: "POST",
      body: JSON.stringify({ source, text }),
    }),
  unmergeReport: (reportId) =>
    request(`/v1/reports/${reportId}/unmerge`, { method: "POST" }),
  acceptMerge: (clusterId) =>
    request(`/v1/clusters/${clusterId}/accept-merge`, { method: "POST" }),
  toggleOutage: () => request("/v1/outage/toggle", { method: "POST" }),
  approveDispatch: (planId, idempotencyKey) =>
    request(`/v1/dispatch/${planId}/approve`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  resetSession: () => request("/v1/reset", { method: "POST" }),
};
