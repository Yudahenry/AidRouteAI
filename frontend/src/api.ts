import { sessionId } from "./session";
import type { Health, State } from "./types";

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

async function call<T>(path: string, init: RequestInit = {}, headers: Record<string, string> = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", "X-Session-ID": sessionId(), ...headers },
    });
  } catch {
    throw new ApiError(0, "NETWORK", "Cannot reach the AidRoute API. Check your connection and try again.");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = body?.error;
    throw new ApiError(res.status, err?.code ?? "HTTP_ERROR", err?.message ?? `Request failed (${res.status}).`);
  }
  return body as T;
}

const post = <T,>(path: string, body?: unknown, headers?: Record<string, string>) =>
  call<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }, headers);

export const api = {
  health: () => call<Health>("/health"),
  state: () => call<State>("/v1/state"),
  submitReport: (text: string, source: string) => post("/v1/reports", { text, source }),
  unmerge: (reportId: string) => post(`/v1/reports/${reportId}/unmerge`),
  acceptMerge: (clusterId: string) => post(`/v1/clusters/${clusterId}/accept-merge`),
  dismissMerge: (clusterId: string) => post(`/v1/clusters/${clusterId}/dismiss-merge`),
  approve: (planId: string, key: string) =>
    post<{ message: string; replayed: boolean }>(`/v1/dispatch/${planId}/approve`, undefined, { "Idempotency-Key": key }),
  reject: (planId: string) => post(`/v1/dispatch/${planId}/reject`),
  toggleOutage: () => post<{ outage: boolean }>("/v1/outage/toggle"),
  reset: () => post("/v1/reset"),
  seedDemo: () => post<{ submitted: number }>("/v1/demo/seed"),
};
