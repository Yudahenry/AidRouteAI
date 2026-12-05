import { Html, Line } from "@react-three/drei";
import type { Actions } from "../components/Incident";
import type { MergeSuggestion, Pillar } from "./model";
import { PRIORITY_COLOR } from "./palette";

/** The decision floats above the pair so it never hides the pillars it is about. */
const SEAM_LIFT = 110;

export type SeamProps = {
  merges: MergeSuggestion[];
  pillars: Pillar[];
  baseOf: (p: Pillar) => number;
  actions: Actions;
};

/** "Never erase a victim": two possible duplicates stay two pillars, stitched by a dashed seam
 *  until a person decides. Same reason text and same actions as the seam on the 2D board. */
export function Seam({ merges, pillars, baseOf, actions }: SeamProps) {
  const byId = new Map(pillars.map((p) => [p.clusterId, p]));
  return (
    <group>
      {merges.map((m) => {
        const a = byId.get(m.fromClusterId);
        const b = byId.get(m.toClusterId);
        if (!a || !b) return null;
        const ya = baseOf(a) + 2, yb = baseOf(b) + 2;
        const busy = actions.busy.has(m.fromClusterId);
        return (
          <group key={m.fromClusterId}>
            <Line points={[[a.position.x, ya, a.position.z], [b.position.x, yb, b.position.z]]}
                  color={PRIORITY_COLOR.P0_CRITICAL} lineWidth={3} dashed dashSize={4} gapSize={3} />
            <Html position={[(a.position.x + b.position.x) / 2, Math.max(ya, yb) + SEAM_LIFT, (a.position.z + b.position.z) / 2]}
                  center zIndexRange={[40, 30]}>
              <div className="map-seam" role="group" aria-label="Merge decision">
                <p><strong>Possible duplicate.</strong> {m.reason}</p>
                <div className="map-seam-actions">
                  <button className="btn" disabled={busy} onClick={() => actions.acceptMerge(m.fromClusterId)}>Merge</button>
                  <button className="btn" disabled={busy} onClick={() => actions.dismissMerge(m.fromClusterId)}>Keep separate</button>
                </div>
              </div>
            </Html>
          </group>
        );
      })}
    </group>
  );
}
