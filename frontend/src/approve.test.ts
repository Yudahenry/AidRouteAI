import { describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { approvePlan } from "./approve";

const ok = { message: "Approved", replayed: false };

describe("approvePlan", () => {
  it("a double tap sends one request, so stock is cut once even before the server dedupes", async () => {
    const send = vi.fn(async () => ok);
    await Promise.all([approvePlan("plan-a", send), approvePlan("plan-a", send)]);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("retries after a network error with the same Idempotency-Key", async () => {
    const send = vi.fn()
      .mockRejectedValueOnce(new ApiError(0, "NETWORK", "offline"))
      .mockResolvedValueOnce(ok);
    await expect(approvePlan("plan-b", send)).rejects.toThrow("offline");
    await approvePlan("plan-b", send);
    expect(send.mock.calls[1]?.[1]).toBe(send.mock.calls[0]?.[1]);
  });

  it("uses a fresh key after the server answered (success or a real error)", async () => {
    const send = vi.fn()
      .mockRejectedValueOnce(new ApiError(409, "PLAN_NOT_DRAFT", "already decided"))
      .mockResolvedValueOnce(ok)
      .mockResolvedValueOnce(ok);
    await expect(approvePlan("plan-c", send)).rejects.toThrow();
    await approvePlan("plan-c", send);
    await approvePlan("plan-c", send);
    const keys = send.mock.calls.map((c) => c[1]);
    expect(new Set(keys).size).toBe(3);
  });
});
