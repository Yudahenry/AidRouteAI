import { Html, Line } from "@react-three/drei";
import { useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { Color, CylinderGeometry, type InstancedMesh, Matrix4 } from "three";
import { PRIORITY_LABEL } from "../format";
import { pillarHeight, type Pillar } from "./model";
import { INK, OK, PRIORITY_COLOR } from "./palette";

const CORE_RADIUS = 6;
const SHELL_RADIUS = 9;
const UNKNOWN_HEIGHT = 8;

export type PillarsProps = {
  pillars: Pillar[];
  baseOf: (p: Pillar) => number;
  selectedId: string | null;
  onSelect: (clusterId: string) => void;
};

const coreHeight = (p: Pillar) => (p.people.kind === "known" ? pillarHeight(p.people.min) : 0);
export const shellHeight = (p: Pillar) => (p.people.kind === "known" ? pillarHeight(p.people.max) : UNKNOWN_HEIGHT);
const rangeText = (p: Pillar) =>
  p.people.kind === "unknown" ? "count unknown"
    : p.people.min === p.people.max ? `${p.people.min}` : `${p.people.min}–${p.people.max}`;

function circle(radius: number): [number, number, number][] {
  return Array.from({ length: 33 }, (_, i) => {
    const a = (i / 32) * Math.PI * 2;
    return [Math.cos(a) * radius, 0, Math.sin(a) * radius];
  });
}
const CAP_RING = circle(SHELL_RADIUS);
const SELECT_RING = circle(SHELL_RADIUS + 6);

/** Solid core = fewest people reported, ghost shell = most. Always instanced: 2 draw calls for any count. */
function Bodies({ pillars, baseOf, onSelect }: Omit<PillarsProps, "selectedId">) {
  const core = useRef<InstancedMesh>(null);
  const shell = useRef<InstancedMesh>(null);
  const invalidate = useThree((s) => s.invalidate);
  const [coreGeo, shellGeo] = useMemo(() => {
    const c = new CylinderGeometry(CORE_RADIUS, CORE_RADIUS, 1, 20).translate(0, 0.5, 0);
    const s = new CylinderGeometry(SHELL_RADIUS, SHELL_RADIUS, 1, 20).translate(0, 0.5, 0);
    return [c, s];
  }, []);
  useEffect(() => () => { coreGeo.dispose(); shellGeo.dispose(); }, [coreGeo, shellGeo]);

  useLayoutEffect(() => {
    const m = new Matrix4();
    const color = new Color();
    pillars.forEach((p, i) => {
      const base = baseOf(p);
      color.set(PRIORITY_COLOR[p.priority]);
      m.makeScale(1, Math.max(coreHeight(p), 0.001), 1).setPosition(p.position.x, base, p.position.z);
      core.current?.setMatrixAt(i, m);
      core.current?.setColorAt(i, color);
      m.makeScale(1, shellHeight(p), 1).setPosition(p.position.x, base, p.position.z);
      shell.current?.setMatrixAt(i, m);
      shell.current?.setColorAt(i, color);
    });
    for (const mesh of [core.current, shell.current]) {
      if (!mesh) continue;
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
      mesh.computeBoundingSphere();
    }
    invalidate();
  }, [pillars, baseOf, invalidate]);

  const pick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    const p = e.instanceId === undefined ? undefined : pillars[e.instanceId];
    if (p) onSelect(p.clusterId);
  };
  const count = pillars.length;
  return (
    <>
      <instancedMesh key={`core-${count}`} ref={core} args={[coreGeo, undefined, count]} onClick={pick}>
        <meshLambertMaterial />
      </instancedMesh>
      <instancedMesh key={`shell-${count}`} ref={shell} args={[shellGeo, undefined, count]} onClick={pick}>
        <meshLambertMaterial transparent opacity={0.28} depthWrite={false} />
      </instancedMesh>
    </>
  );
}

/** Verification status sits on top of the shell, readable from any angle. */
function Cap({ pillar, top }: { pillar: Pillar; top: number }) {
  const { x, z } = pillar.position;
  switch (pillar.status) {
    case "CORROBORATED":
      return (
        <mesh position={[x, top + 0.3, z]} rotation-x={-Math.PI / 2}>
          <circleGeometry args={[SHELL_RADIUS, 24]} />
          <meshBasicMaterial color={OK} />
        </mesh>
      );
    case "SINGLE_SOURCE_READY":
      return <Line points={CAP_RING} position={[x, top + 0.3, z]} color={INK} lineWidth={2} />;
    case "UNVERIFIED_DRAFT":
      return <Line points={CAP_RING} position={[x, top + 0.3, z]} color={INK} lineWidth={2} dashed dashSize={3} gapSize={2.5} />;
    case "NEEDS_FIELD_CHECK":
      return null; // drawn as a "?" on the label, which always faces the camera
    default:
      return pillar.status satisfies never;
  }
}

export function Pillars({ pillars, baseOf, selectedId, onSelect }: PillarsProps) {
  const selected = pillars.find((p) => p.clusterId === selectedId);
  return (
    <group>
      <Bodies pillars={pillars} baseOf={baseOf} onSelect={onSelect} />
      {pillars.map((p) => {
        const top = baseOf(p) + shellHeight(p);
        return (
          <group key={p.clusterId}>
            <Cap pillar={p} top={top} />
            <Html position={[p.position.x, top + 6, p.position.z]} center zIndexRange={[20, 0]}
                  className="map-label-anchor">
              <span className={`map-label map-label--${PRIORITY_LABEL[p.priority].toLowerCase()}`}
                    data-selected={p.clusterId === selectedId || undefined} aria-hidden="true">
                {p.status === "NEEDS_FIELD_CHECK" && <span className="map-q" title="Needs field check">?</span>}
                {PRIORITY_LABEL[p.priority]} · {rangeText(p)}
              </span>
            </Html>
          </group>
        );
      })}
      {selected && (
        <Line points={SELECT_RING} position={[selected.position.x, baseOf(selected) + 0.6, selected.position.z]}
              color={INK} lineWidth={3} />
      )}
    </group>
  );
}
