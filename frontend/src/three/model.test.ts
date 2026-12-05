import { describe, expect, it } from "vitest";
import type { Cluster, MapLocation, Plan, Post, State } from "../types";
import { FAN_RADIUS, pillarHeight, toSituationModel } from "./model";

const RIVERSIDE: MapLocation = { key: "riverside", name: "Riverside", x: -120, z: 60, elevation: 2, terrain: "river" };
const NORTH: MapLocation = { key: "north_district", name: "North District", x: -60, z: -300, elevation: 8, terrain: "lowland" };

function cluster(over: Partial<Cluster> & Pick<Cluster, "id">): Cluster {
  return {
    priority: "P1_HIGH", location_key: "riverside", location: RIVERSIDE, need_categories: ["water"],
    min_people: 80, max_people: 80, verification_status: "CORROBORATED", clarification_questions: [],
    summary: "s", summary_source: "fallback", suggested_merge_cluster_id: null, suggested_merge_reason: null,
    reports: [], created_at: "2026-12-06T00:00:00Z", ...over,
  };
}

const posts: Post[] = [
  { id: "p-water", name: "North Post", location_key: "north_district", location: NORTH, item: "water_kits", quantity: 200 },
  { id: "p-food", name: "North Post", location_key: "north_district", location: NORTH, item: "food_packs", quantity: 150 },
  { id: "p-boat", name: "Riverside Depot", location_key: "riverside", location: RIVERSIDE, item: "rescue_boats", quantity: 4 },
];

function plan(over: Partial<Plan> & Pick<Plan, "id" | "cluster_id">): Plan {
  return { post_id: "p-water", post_name: "North Post", item: "water_kits", quantity: 45, rationale: "r",
           assumptions: [], planner_mode: "agent", status: "DRAFT", ...over };
}

function state(clusters: Cluster[], plans: Plan[] = []): State {
  return { clusters, plans, posts, traces: [], outage: false };
}

describe("toSituationModel", () => {
  it("passes the people range through and never sums duplicates", () => {
    const m = toSituationModel(state([cluster({ id: "a", min_people: 8, max_people: 15, reports: [] })]));
    expect(m.pillars).toHaveLength(1);
    expect(m.pillars[0]?.people).toEqual({ kind: "known", min: 8, max: 15 });
  });

  it("keeps an unknown count unknown instead of inventing zero", () => {
    const m = toSituationModel(state([cluster({ id: "a", min_people: null, max_people: null })]));
    expect(m.pillars[0]?.people).toEqual({ kind: "unknown" });
  });

  it("turns a P0 merge suggestion into an edge while both clusters stay separate pillars", () => {
    const m = toSituationModel(state([
      cluster({ id: "a", priority: "P0_CRITICAL", need_categories: ["rescue"] }),
      cluster({ id: "b", priority: "P0_CRITICAL", need_categories: ["rescue"], suggested_merge_cluster_id: "a",
                suggested_merge_reason: "same location_key riverside, need rescue, similarity 0.62" }),
    ]));
    expect(m.pillars.map((p) => p.clusterId).sort()).toEqual(["a", "b"]);
    expect(m.merges).toEqual([{
      fromClusterId: "b", toClusterId: "a", reason: "same location_key riverside, need rescue, similarity 0.62",
    }]);
  });

  it("drops a merge edge whose target is no longer on the board", () => {
    const m = toSituationModel(state([cluster({ id: "b", suggested_merge_cluster_id: "gone", suggested_merge_reason: "x" })]));
    expect(m.merges).toEqual([]);
  });

  it("lists clusters without a location as unplaced instead of dropping them", () => {
    const m = toSituationModel(state(
      [cluster({ id: "u", location_key: null, location: null, verification_status: "NEEDS_FIELD_CHECK",
                 clarification_questions: ["Where exactly is this?"] })],
      [plan({ id: "pl", cluster_id: "u" })],
    ));
    expect(m.pillars).toEqual([]);
    expect(m.unplaced).toHaveLength(1);
    expect(m.unplaced[0]?.questions).toEqual(["Where exactly is this?"]);
    expect(m.unplaced[0]?.plans.map((p) => p.id)).toEqual(["pl"]);
    expect(m.proposed).toEqual([]);
  });

  it("draws approved plans as routes and drafts as proposed routes, ignoring rejected ones", () => {
    const m = toSituationModel(state([cluster({ id: "a" })], [
      plan({ id: "draft", cluster_id: "a" }),
      plan({ id: "ok", cluster_id: "a", status: "APPROVED", planner_mode: "rule" }),
      plan({ id: "no", cluster_id: "a", status: "REJECTED" }),
    ]));
    expect(m.routes.map((r) => r.planId)).toEqual(["ok"]);
    expect(m.proposed.map((r) => r.planId)).toEqual(["draft"]);
    expect(m.proposed[0]).toMatchObject({ from: NORTH, to: RIVERSIDE, label: "AI draft · 45 water kits" });
    expect(m.routes[0]?.label).toBe("Approved · 45 water kits");
  });

  it("groups posts into one depot per post name with all its stock", () => {
    const m = toSituationModel(state([]));
    expect(m.depots.map((d) => [d.name, d.stock.length])).toEqual([["North Post", 2], ["Riverside Depot", 1]]);
  });

  it("summarizes the scene for screen readers", () => {
    const m = toSituationModel(state([
      cluster({ id: "a", priority: "P0_CRITICAL" }),
      cluster({ id: "b", priority: "P0_CRITICAL", suggested_merge_cluster_id: "a", suggested_merge_reason: "r" }),
      cluster({ id: "u", location: null, location_key: null }),
    ], [plan({ id: "ok", cluster_id: "a", status: "APPROVED" })]));
    expect(m.ariaLabel).toBe("2 P0 incidents, 1 P1, 0 P2, 1 merge suggestion, 1 approved dispatch, 0 draft dispatches, 1 incident without a location.");
  });
});

describe("placement", () => {
  it("fans out clusters that share a location so no pillar hides another", () => {
    const m = toSituationModel(state([cluster({ id: "a" }), cluster({ id: "b" }), cluster({ id: "c" })]));
    const keys = m.pillars.map((p) => `${Math.round(p.position.x)},${Math.round(p.position.z)}`);
    expect(new Set(keys).size).toBe(3);
    for (const p of m.pillars) {
      expect(Math.hypot(p.position.x - RIVERSIDE.x, p.position.z - RIVERSIDE.z)).toBeCloseTo(FAN_RADIUS, 5);
    }
  });

  it("puts a lone cluster exactly on its location", () => {
    const m = toSituationModel(state([cluster({ id: "a" })]));
    expect(m.pillars[0]?.position).toEqual({ x: RIVERSIDE.x, z: RIVERSIDE.z });
  });

  it("routes start at the depot and end at the pillar's fanned-out position", () => {
    const m = toSituationModel(state([cluster({ id: "a" }), cluster({ id: "b" })], [plan({ id: "d", cluster_id: "b" })]));
    const b = m.pillars.find((p) => p.clusterId === "b");
    const depot = m.depots.find((d) => d.name === "North Post");
    expect(m.proposed[0]?.toPoint).toEqual(b?.position);
    expect(m.proposed[0]?.fromPoint).toEqual(depot?.position);
  });
});

describe("pillarHeight", () => {
  it("uses a sqrt scale clamped to 8-120 so a large camp does not dwarf a family", () => {
    expect(pillarHeight(0)).toBe(8);
    expect(pillarHeight(25)).toBe(50);
    expect(pillarHeight(100)).toBe(100);
    expect(pillarHeight(10_000)).toBe(120);
    expect(pillarHeight(15)).toBeGreaterThan(pillarHeight(8));
  });
});

describe("peopleText", () => {
  it("reads exactly like the 2D board", async () => {
    const { peopleText } = await import("./model");
    expect(peopleText({ kind: "known", min: 6, max: 6 })).toBe("6 people");
    expect(peopleText({ kind: "known", min: 8, max: 15 })).toBe("8–15 people");
    expect(peopleText({ kind: "unknown" })).toBe("People count unknown");
  });
});

describe("tourStops", () => {
  const seamState = () => state([
    cluster({ id: "a", priority: "P0_CRITICAL", need_categories: ["rescue"] }),
    cluster({ id: "b", priority: "P0_CRITICAL", need_categories: ["rescue"], suggested_merge_cluster_id: "a",
              suggested_merge_reason: "r" }),
    cluster({ id: "c", location: NORTH, location_key: "north_district" }),
  ], [plan({ id: "d", cluster_id: "c" })]);

  it("opens on the merge seam, then a P0, then a dispatch, then the overview", async () => {
    const { tourStops } = await import("./camera");
    const m = toSituationModel(seamState());
    const stops = tourStops(m);
    expect(stops.map((s) => s.label)).toEqual(["Possible duplicate", "P0 incident", "Draft dispatch", "Overview"]);
    const [a, b] = m.pillars;
    expect(stops[0]?.target).toEqual({ x: ((a?.position.x ?? 0) + (b?.position.x ?? 0)) / 2,
                                       z: ((a?.position.z ?? 0) + (b?.position.z ?? 0)) / 2 });
  });

  it("skips stops it has nothing to show for, and always ends on the overview", async () => {
    const { tourStops } = await import("./camera");
    const stops = tourStops(toSituationModel(state([cluster({ id: "x" })])));
    expect(stops.map((s) => s.label)).toEqual(["Overview"]);
  });

  it("focusP0 picks the selected P0, else the first P0, else nothing", async () => {
    const { focusP0 } = await import("./camera");
    const m = toSituationModel(seamState());
    expect(focusP0(m, "b")).toEqual(m.pillars[1]?.position);
    expect(focusP0(m, "c")).toEqual(m.pillars[0]?.position);
    expect(focusP0(toSituationModel(state([cluster({ id: "x" })])), null)).toBeNull();
  });
});
