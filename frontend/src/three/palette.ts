import type { Priority, Verification } from "../types";

/** Same tokens as the 2D board (styles/app.css), so a P0 is the same red in both views. */
export const PRIORITY_COLOR: Record<Priority, string> = {
  P0_CRITICAL: "#C8102E",
  P1_HIGH: "#B7791F",
  P2_STANDARD: "#5B7083",
};
export const INK = "#1B2433";
export const OK = "#0F7B6C";
export const LLM = "#2F5DA8";
export const MUTED = "#55627A";

export const STATUS_CAP: Record<Verification, string> = {
  CORROBORATED: "Solid cap: corroborated by 2+ sources",
  SINGLE_SOURCE_READY: "Outline cap: single source",
  NEEDS_FIELD_CHECK: "Question mark: needs a field check",
  UNVERIFIED_DRAFT: "Dashed cap: unverified draft",
};
