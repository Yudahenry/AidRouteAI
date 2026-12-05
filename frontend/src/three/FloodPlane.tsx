import { DoubleSide } from "three";
import { MAP_HALF } from "./heightfield";
import { LLM } from "./palette";

/** Illustrative flood level in meters. Not a forecast. */
export function FloodPlane({ level }: { level: number }) {
  return (
    <mesh rotation-x={-Math.PI / 2} position-y={level} renderOrder={1}>
      <planeGeometry args={[MAP_HALF * 2, MAP_HALF * 2]} />
      <meshBasicMaterial color={LLM} transparent opacity={0.16} depthWrite={false} side={DoubleSide} />
    </mesh>
  );
}
