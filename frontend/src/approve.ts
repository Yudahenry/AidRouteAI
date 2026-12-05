/**
 * The one approve path for both views. One Idempotency-Key per approve intent: a network
 * error keeps the key so the retry is the same request; a server answer (ok or error) ends
 * the intent. A second tap while a request is open joins it instead of sending another.
 */
import { ApiError, api } from "./api";

type Approved = Awaited<ReturnType<typeof api.approve>>;

const keys = new Map<string, string>();
const inFlight = new Map<string, Promise<Approved>>();

export function approvePlan(planId: string, send: typeof api.approve = api.approve): Promise<Approved> {
  const running = inFlight.get(planId);
  if (running) return running;
  const key = keys.get(planId) ?? crypto.randomUUID();
  keys.set(planId, key);
  const request = send(planId, key)
    .then((r) => { keys.delete(planId); return r; })
    .catch((e: unknown) => {
      if (!(e instanceof ApiError) || e.status !== 0) keys.delete(planId);
      throw e;
    })
    .finally(() => inFlight.delete(planId));
  inFlight.set(planId, request);
  return request;
}
