import { describe, expect, it } from "vitest";
import { SEA_START_Z, terrainHeight } from "./heightfield";

const anchors = [
  { x: -120, z: 60, elevation: 2 },
  { x: -330, z: -260, elevation: 52 },
  { x: 40, z: -40, elevation: 10 },
];

describe("terrainHeight", () => {
  it("sits exactly on each gazetteer elevation so pillar bases never float or sink", () => {
    for (const a of anchors) expect(terrainHeight(a.x, a.z, anchors)).toBe(a.elevation);
  });

  it("is deterministic: the same map every load", () => {
    expect(terrainHeight(123, -77, anchors)).toBe(terrainHeight(123, -77, anchors));
  });

  it("drops below sea level past the coastline", () => {
    expect(terrainHeight(0, SEA_START_Z + 60, anchors)).toBeLessThan(0);
  });

  it("stays between the lowest and highest anchor away from the coast (noise is small)", () => {
    const h = terrainHeight(-200, -100, anchors);
    expect(h).toBeGreaterThan(2 - 4);
    expect(h).toBeLessThan(52 + 4);
  });
});
