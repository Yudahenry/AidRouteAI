import type { Cluster, Priority, Verification } from "./types";

export const PRIORITY_LABEL: Record<Priority, string> = { P0_CRITICAL: "P0", P1_HIGH: "P1", P2_STANDARD: "P2" };
export const PRIORITY_NAME: Record<Priority, string> = {
  P0_CRITICAL: "Critical", P1_HIGH: "High", P2_STANDARD: "Standard",
};
export const VERIFICATION_LABEL: Record<Verification, string> = {
  CORROBORATED: "Corroborated by 2+ sources",
  SINGLE_SOURCE_READY: "Single source",
  NEEDS_FIELD_CHECK: "Needs field check",
  UNVERIFIED_DRAFT: "Unverified draft",
};

export const place = (key: string | null) =>
  key ? key.split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ") : "Location unknown";

export const item = (key: string) => key.replace(/_/g, " ");

/** Counts are always a range, never a sum of duplicate reports. */
export function people(c: Pick<Cluster, "min_people" | "max_people">): string {
  if (c.min_people == null || c.max_people == null) return "People count unknown";
  if (c.min_people === c.max_people) return `${c.min_people} ${c.min_people === 1 ? "person" : "people"}`;
  return `${c.min_people}–${c.max_people} people`;
}
