import { Line } from "@react-three/drei";
import { useEffect, useMemo } from "react";
import { Color, Float32BufferAttribute, PlaneGeometry } from "three";
import { MAP_HALF, terrainHeight, type Anchor } from "./heightfield";

const SEGMENTS = 128;
const LOW = new Color("#dfe6da");
const MID = new Color("#c4cfbb");
const HIGH = new Color("#b3a98f");
const SHORE = new Color("#e4ddc8");

/** River course through Riverside and Old Market to the sea (illustrative). */
const RIVER: [number, number][] = [[-480, -120], [-300, -40], [-120, 60], [-20, 160], [40, 300], [70, 480]];

function riverPoints(anchors: Anchor[]): [number, number, number][] {
  const pts: [number, number, number][] = [];
  for (let i = 0; i < RIVER.length - 1; i++) {
    const [ax, az] = RIVER[i] ?? [0, 0];
    const [bx, bz] = RIVER[i + 1] ?? [0, 0];
    for (let t = 0; t < 1; t += 0.05) {
      const x = ax + (bx - ax) * t, z = az + (bz - az) * t;
      pts.push([x, Math.max(terrainHeight(x, z, anchors), 0) + 0.8, z]);
    }
  }
  return pts;
}

export function Terrain({ anchors }: { anchors: Anchor[] }) {
  const geometry = useMemo(() => {
    const g = new PlaneGeometry(MAP_HALF * 2, MAP_HALF * 2, SEGMENTS, SEGMENTS);
    g.rotateX(-Math.PI / 2);
    const pos = g.attributes.position;
    if (!pos) return g;
    const colors = new Float32Array(pos.count * 3);
    const c = new Color();
    for (let i = 0; i < pos.count; i++) {
      const h = terrainHeight(pos.getX(i), pos.getZ(i), anchors);
      pos.setY(i, h);
      if (h < 1.5) c.copy(SHORE);
      else if (h < 12) c.copy(LOW).lerp(MID, (h - 1.5) / 10.5);
      else c.copy(MID).lerp(HIGH, Math.min(1, (h - 12) / 40));
      c.toArray(colors, i * 3);
    }
    g.setAttribute("color", new Float32BufferAttribute(colors, 3));
    g.computeVertexNormals();
    return g;
  }, [anchors]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  const river = useMemo(() => riverPoints(anchors), [anchors]);

  return (
    <group>
      <mesh geometry={geometry}>
        <meshLambertMaterial vertexColors flatShading />
      </mesh>
      <mesh rotation-x={-Math.PI / 2} position-y={0}>
        <planeGeometry args={[MAP_HALF * 3, MAP_HALF * 3]} />
        <meshBasicMaterial color="#b9cddd" />
      </mesh>
      <Line points={river} color="#7fa3c4" lineWidth={5} />
    </group>
  );
}
