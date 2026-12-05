/**
 * Illustrative terrain for the situation map. Not survey data: heights are an inverse-distance
 * blend of the synthetic gazetteer elevations plus small seeded noise, so every location sits
 * exactly on its listed elevation and the map looks the same on every load.
 */
export type Anchor = { x: number; z: number; elevation: number };

/** Map half-size in meters (the gazetteer grid is 1000 x 1000, origin at the center). */
export const MAP_HALF = 500;
/** The land falls into the sea south of this line. */
export const SEA_START_Z = 430;
/** River course through Riverside and Old Market to the sea (illustrative). */
export const RIVER: [number, number][] = [[-480, -120], [-300, -40], [-120, 60], [-20, 160], [40, 300], [70, 480]];

const NOISE_AMPLITUDE = 3; // meters, either way
const NOISE_CELL = 110; // meters per noise cell
const CALM_RADIUS = 40; // noise fades to zero at an anchor so its elevation stays exact

const hash = (ix: number, iz: number) => {
  const s = Math.sin(ix * 127.1 + iz * 311.7) * 43758.5453;
  return s - Math.floor(s);
};
const smooth = (t: number) => t * t * (3 - 2 * t);

const valueNoise = (x: number, z: number) => {
  const ix = Math.floor(x), iz = Math.floor(z);
  const fx = smooth(x - ix), fz = smooth(z - iz);
  const top = hash(ix, iz) + (hash(ix + 1, iz) - hash(ix, iz)) * fx;
  const bottom = hash(ix, iz + 1) + (hash(ix + 1, iz + 1) - hash(ix, iz + 1)) * fx;
  return top + (bottom - top) * fz; // 0..1
};

export function terrainHeight(x: number, z: number, anchors: Anchor[]): number {
  let weighted = 0, total = 0, nearest = Infinity;
  for (const a of anchors) {
    const d2 = (x - a.x) ** 2 + (z - a.z) ** 2;
    if (d2 === 0) return a.elevation;
    const w = 1 / d2;
    weighted += w * a.elevation;
    total += w;
    nearest = Math.min(nearest, d2);
  }
  const base = total > 0 ? weighted / total : 5;
  const calm = Number.isFinite(nearest) ? 1 - Math.exp(-nearest / CALM_RADIUS ** 2) : 1;
  const noise = (valueNoise(x / NOISE_CELL, z / NOISE_CELL) * 2 - 1) * NOISE_AMPLITUDE * calm;
  const coast = z > SEA_START_Z ? -(z - SEA_START_Z) * 0.25 : 0;
  return base + noise + coast;
}
