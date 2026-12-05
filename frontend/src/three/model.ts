/**
 * The 3D map's only data source. A pure function of the same /v1/state the 2D board renders,
 * so the two views cannot disagree: ranges pass through untouched, nothing is summed, and a
 * cluster without a location is listed as unplaced rather than dropped.
 */
import { item, people } from "../format";
import type { Cluster, MapLocation, Plan, Priority, State, Verification } from "../types";

export type Point = { x: number; z: number };

/** Clusters at the same location fan out on this radius (meters) so no pillar hides another. */
export const FAN_RADIUS = 34;
/** Depots sit beside their location, away from the pillar fan. */
export const DEPOT_OFFSET: Point = { x: 80, z: -80 };

/** Pillar height in scene units: sqrt scale, clamped 8-120, so a camp of 300 does not dwarf a family of 5. */
export const pillarHeight = (people: number) => Math.min(120, Math.max(8, Math.round(10 * Math.sqrt(people))));

export type PeopleRange = { kind: "known"; min: number; max: number } | { kind: "unknown" };

export type Pillar = {
  clusterId: string;
  priority: Priority;
  location: MapLocation;
  position: Point;
  people: PeopleRange;
  status: Verification;
  needs: string[];
  summary: string | null;
  summaryByLlm: boolean;
};

export type StockChip = { postId: string; item: string; quantity: number };
export type Depot = { name: string; location: MapLocation; position: Point; stock: StockChip[] };

export type MergeSuggestion = { fromClusterId: string; toClusterId: string; reason: string };

type RouteBase = {
  planId: string;
  clusterId: string;
  postId: string;
  postName: string;
  item: string;
  quantity: number;
  from: MapLocation;
  to: MapLocation;
  fromPoint: Point;
  toPoint: Point;
  label: string;
};
export type Route = RouteBase & { kind: "approved" };
export type ProposedRoute = RouteBase & { kind: "draft"; plannerMode: Plan["planner_mode"] };

export type Unplaced = {
  clusterId: string;
  priority: Priority;
  people: PeopleRange;
  status: Verification;
  needs: string[];
  questions: string[];
  reportTexts: string[];
  plans: Plan[];
};

export type SituationModel = {
  pillars: Pillar[];
  depots: Depot[];
  merges: MergeSuggestion[];
  routes: Route[];
  proposed: ProposedRoute[];
  unplaced: Unplaced[];
  ariaLabel: string;
};

const peopleRange = (c: Pick<Cluster, "min_people" | "max_people">): PeopleRange =>
  c.min_people == null || c.max_people == null ? { kind: "unknown" } : { kind: "known", min: c.min_people, max: c.max_people };

/** Same wording as the 2D board ("6 people", "8–15 people"), so both views read the same. */
export const peopleText = (r: PeopleRange) =>
  people(r.kind === "known" ? { min_people: r.min, max_people: r.max } : { min_people: null, max_people: null });

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function toSituationModel(state: State): SituationModel {
  const pillars: Pillar[] = [];
  const unplaced: Unplaced[] = [];
  const placedAt = new Map<string, MapLocation>();
  const pointOf = new Map<string, Point>();
  const siblings = new Map<string, string[]>(); // location key -> cluster ids, in board order
  for (const c of state.clusters) {
    if (c.location) siblings.set(c.location.key, [...(siblings.get(c.location.key) ?? []), c.id]);
  }

  for (const c of state.clusters) {
    if (c.location) {
      const group = siblings.get(c.location.key) ?? [c.id];
      const i = group.indexOf(c.id);
      const angle = (2 * Math.PI * i) / group.length;
      const position = group.length === 1
        ? { x: c.location.x, z: c.location.z }
        : { x: c.location.x + FAN_RADIUS * Math.cos(angle), z: c.location.z + FAN_RADIUS * Math.sin(angle) };
      placedAt.set(c.id, c.location);
      pointOf.set(c.id, position);
      pillars.push({
        clusterId: c.id, priority: c.priority, location: c.location, position, people: peopleRange(c),
        status: c.verification_status, needs: c.need_categories, summary: c.summary,
        summaryByLlm: c.summary_source === "llm",
      });
    } else {
      unplaced.push({
        clusterId: c.id, priority: c.priority, people: peopleRange(c), status: c.verification_status,
        needs: c.need_categories, questions: c.clarification_questions, reportTexts: c.reports.map((r) => r.text),
        plans: state.plans.filter((p) => p.cluster_id === c.id && p.status !== "REJECTED"),
      });
    }
  }

  const onBoard = new Set(state.clusters.map((c) => c.id));
  const merges: MergeSuggestion[] = state.clusters.flatMap((c) =>
    c.suggested_merge_cluster_id && onBoard.has(c.suggested_merge_cluster_id)
      ? [{ fromClusterId: c.id, toClusterId: c.suggested_merge_cluster_id, reason: c.suggested_merge_reason ?? "" }]
      : [],
  );

  const depotsByName = new Map<string, Depot>();
  const postLocation = new Map<string, MapLocation>();
  const depotPoint = (loc: MapLocation): Point => ({ x: loc.x + DEPOT_OFFSET.x, z: loc.z + DEPOT_OFFSET.z });
  for (const p of state.posts) {
    if (!p.location) continue;
    postLocation.set(p.id, p.location);
    const depot = depotsByName.get(p.name) ?? { name: p.name, location: p.location, position: depotPoint(p.location), stock: [] };
    depot.stock.push({ postId: p.id, item: p.item, quantity: p.quantity });
    depotsByName.set(p.name, depot);
  }

  const routes: Route[] = [];
  const proposed: ProposedRoute[] = [];
  for (const p of state.plans) {
    const from = postLocation.get(p.post_id);
    const to = placedAt.get(p.cluster_id);
    const toPoint = pointOf.get(p.cluster_id);
    if (!from || !to || !toPoint || p.status === "REJECTED") continue; // unplaced plans are listed under Unplaced
    const base = { planId: p.id, clusterId: p.cluster_id, postId: p.post_id, postName: p.post_name, item: p.item,
                   quantity: p.quantity, from, to, fromPoint: depotPoint(from), toPoint };
    const what = `${p.quantity} ${item(p.item)}`;
    if (p.status === "APPROVED") routes.push({ ...base, kind: "approved", label: `Approved · ${what}` });
    else proposed.push({ ...base, kind: "draft", plannerMode: p.planner_mode,
                         label: `${p.planner_mode === "agent" ? "AI draft" : "Rule draft"} · ${what}` });
  }

  const count = (pr: Priority) => state.clusters.filter((c) => c.priority === pr).length;
  const ariaLabel = [
    plural(count("P0_CRITICAL"), "P0 incident", "P0 incidents"),
    `${count("P1_HIGH")} P1`,
    `${count("P2_STANDARD")} P2`,
    plural(merges.length, "merge suggestion", "merge suggestions"),
    plural(routes.length, "approved dispatch", "approved dispatches"),
    plural(proposed.length, "draft dispatch", "draft dispatches"),
    plural(unplaced.length, "incident without a location", "incidents without a location"),
  ].join(", ") + ".";

  return { pillars, depots: [...depotsByName.values()], merges, routes, proposed, unplaced, ariaLabel };
}
