const KEY = "aidroute.session";

/** One UUID v4 per browser tab. Isolation on the API side is by this id (no accounts). */
export function sessionId(): string {
  let id = sessionStorage.getItem(KEY);
  if (!id) {
    id = crypto.randomUUID();
    sessionStorage.setItem(KEY, id);
  }
  return id;
}
