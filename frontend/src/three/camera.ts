/** Where the camera goes. Pure, so the tour order is tested rather than eyeballed. */
import type { Point, SituationModel } from "./model";

export type TourStop = { label: string; target: Point; distance: number };

export const CLOSE = 300;
export const OVERVIEW: TourStop = { label: "Overview", target: { x: 0, z: 40 }, distance: 900 };
export const FOCUS_MS = 900;
export const STOP_MS = 4000;

const mid = (a: Point, b: Point): Point => ({ x: (a.x + b.x) / 2, z: (a.z + b.z) / 2 });

export function tourStops(m: SituationModel): TourStop[] {
  const stops: TourStop[] = [];
  const at = new Map(m.pillars.map((p) => [p.clusterId, p.position]));
  const seam = m.merges.find((s) => at.has(s.fromClusterId) && at.has(s.toClusterId));
  const a = seam && at.get(seam.fromClusterId), b = seam && at.get(seam.toClusterId);
  if (a && b) stops.push({ label: "Possible duplicate", target: mid(a, b), distance: CLOSE });
  const p0 = m.pillars.find((p) => p.priority === "P0_CRITICAL");
  if (p0) stops.push({ label: "P0 incident", target: p0.position, distance: CLOSE });
  const route = m.routes[0] ?? m.proposed[0];
  if (route) stops.push({
    label: route.kind === "approved" ? "Approved dispatch" : "Draft dispatch",
    target: mid(route.fromPoint, route.toPoint), distance: CLOSE + 150,
  });
  return [...stops, OVERVIEW];
}

export function focusP0(m: SituationModel, selectedId: string | null): Point | null {
  const p0s = m.pillars.filter((p) => p.priority === "P0_CRITICAL");
  return (p0s.find((p) => p.clusterId === selectedId) ?? p0s[0])?.position ?? null;
}
