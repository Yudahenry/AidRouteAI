import { Html } from "@react-three/drei";
import { item } from "../format";
import type { Depot } from "./model";
import { MUTED } from "./palette";

const SIZE = 16;
const MAX_CHIPS = 3;

export type DepotsProps = { depots: Depot[]; baseOf: (d: Depot) => number };

export function Depots({ depots, baseOf }: DepotsProps) {
  return (
    <group>
      {depots.map((d) => {
        const base = baseOf(d);
        const shown = d.stock.slice(0, MAX_CHIPS);
        const more = d.stock.length - shown.length;
        return (
          <group key={d.name} position={[d.position.x, base, d.position.z]}>
            <mesh position-y={SIZE / 2}>
              <boxGeometry args={[SIZE, SIZE, SIZE]} />
              <meshLambertMaterial color={MUTED} />
            </mesh>
            <Html position={[SIZE / 2, SIZE, 0]} zIndexRange={[10, 0]} className="map-label-anchor">
              <div className="map-depot" aria-hidden="true">
                <strong>{d.name}</strong>
                {shown.map((s) => (
                  <span key={s.postId} className="map-chip"><span className="num">{s.quantity}</span> {item(s.item)}</span>
                ))}
                {more > 0 && <span className="map-chip map-chip--more">+{more} more</span>}
              </div>
            </Html>
          </group>
        );
      })}
    </group>
  );
}
