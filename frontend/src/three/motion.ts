import { useSyncExternalStore } from "react";

/** The only motion the map is allowed (see the motion table in the 3D spec). */
export const MOTION = {
  pillarGrowMs: 300,
  selectionMs: 150,
  routeMarkerMs: 1600,
} as const;

const query = "(prefers-reduced-motion: reduce)";
const subscribe = (cb: () => void) => {
  const mq = window.matchMedia(query);
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
};

export const useReducedMotion = () =>
  useSyncExternalStore(subscribe, () => window.matchMedia(query).matches, () => false);
