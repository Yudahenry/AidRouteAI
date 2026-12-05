import { Html, Line } from "@react-three/drei";
import { useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { Color, CylinderGeometry, type Group, type InstancedMesh, Matrix4, type Mesh, type MeshBasicMaterial } from "three";
import { PRIORITY_LABEL } from "../format";
import { pillarHeight, type Pillar } from "./model";
import { MOTION, useReducedMotion } from "./motion";
import { INK, OK, PRIORITY_COLOR } from "./palette";

const CORE_RADIUS = 6;
const SHELL_RADIUS = 9;
const UNKNOWN_HEIGHT = 8;
const PULSE_S = 2.4;
const easeOut = (t: number) => 1 - (1 - t) ** 3;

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
  const reduced = useReducedMotion();
  // pillars present when the map opened appear at full height; later ones grow in once
  const born = useRef<Map<string, number> | null>(null);
  const growing = useRef(false);
  const [coreGeo, shellGeo] = useMemo(() => {
    const c = new CylinderGeometry(CORE_RADIUS, CORE_RADIUS, 1, 20).translate(0, 0.5, 0);
    const s = new CylinderGeometry(SHELL_RADIUS, SHELL_RADIUS, 1, 20).translate(0, 0.5, 0);
    return [c, s];
  }, []);
  useEffect(() => () => { coreGeo.dispose(); shellGeo.dispose(); }, [coreGeo, shellGeo]);

  const layout = (now: number) => {
    const m = new Matrix4();
    const color = new Color();
    let still = false;
    pillars.forEach((p, i) => {
      const t = Math.min(1, (now - (born.current?.get(p.clusterId) ?? -Infinity)) / MOTION.pillarGrowMs);
      if (t < 1) still = true;
      const g = Math.max(easeOut(t), 0.001);
      const base = baseOf(p);
      color.set(PRIORITY_COLOR[p.priority]);
      m.makeScale(1, Math.max(coreHeight(p) * g, 0.001), 1).setPosition(p.position.x, base, p.position.z);
      core.current?.setMatrixAt(i, m);
      core.current?.setColorAt(i, color);
      m.makeScale(1, shellHeight(p) * g, 1).setPosition(p.position.x, base, p.position.z);
      shell.current?.setMatrixAt(i, m);
      shell.current?.setColorAt(i, color);
    });
    for (const mesh of [core.current, shell.current]) {
      if (!mesh) continue;
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
      mesh.computeBoundingSphere();
    }
    growing.current = still;
    invalidate();
  };

  useLayoutEffect(() => {
    const now = performance.now();
    if (born.current === null) born.current = new Map(pillars.map((p) => [p.clusterId, -Infinity]));
    for (const p of pillars) if (!born.current.has(p.clusterId)) born.current.set(p.clusterId, reduced ? -Infinity : now);
    layout(now);
  });

  useFrame(() => { if (growing.current) layout(performance.now()); });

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

/** P0 ground rings breathe once every 2.4 s: the only ambient motion on the map. */
function Pulse({ pillars, baseOf }: Pick<PillarsProps, "pillars" | "baseOf">) {
  const rings = useRef<(Mesh | null)[]>([]);
  const mats = useRef<(MeshBasicMaterial | null)[]>([]);
  const p0 = pillars.filter((p) => p.priority === "P0_CRITICAL");
  useFrame(({ clock, invalidate }) => {
    if (p0.length === 0) return;
    const phase = (clock.getElapsedTime() % PULSE_S) / PULSE_S;
    for (const r of rings.current) r?.scale.setScalar(1 + phase * 1.6);
    for (const m of mats.current) if (m) m.opacity = 0.55 * (1 - phase);
    invalidate();
  });
  return (
    <>
      {p0.map((p, i) => (
        <mesh key={p.clusterId} ref={(m) => { rings.current[i] = m; }} rotation-x={-Math.PI / 2}
              position={[p.position.x, baseOf(p) + 0.4, p.position.z]}>
          <ringGeometry args={[SHELL_RADIUS + 1, SHELL_RADIUS + 3, 32]} />
          <meshBasicMaterial ref={(m) => { mats.current[i] = m; }} color={PRIORITY_COLOR.P0_CRITICAL} transparent depthWrite={false} />
        </mesh>
      ))}
    </>
  );
}

function SelectRing({ pillar, base }: { pillar: Pillar; base: number }) {
  const group = useRef<Group>(null);
  const reduced = useReducedMotion();
  const start = useRef(0);
  useLayoutEffect(() => { start.current = performance.now(); }, [pillar.clusterId]);
  useFrame(({ invalidate }) => {
    const g = group.current;
    if (!g) return;
    const t = reduced ? 1 : Math.min(1, (performance.now() - start.current) / MOTION.selectionMs);
    g.scale.setScalar(0.6 + 0.4 * easeOut(t));
    if (t < 1) invalidate();
  });
  return (
    <group ref={group} position={[pillar.position.x, base + 0.6, pillar.position.z]}>
      <Line points={SELECT_RING} color={INK} lineWidth={3} />
    </group>
  );
}

export function Pillars({ pillars, baseOf, selectedId, onSelect }: PillarsProps) {
  const selected = pillars.find((p) => p.clusterId === selectedId);
  const reduced = useReducedMotion();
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
      {!reduced && <Pulse pillars={pillars} baseOf={baseOf} />}
      {selected && <SelectRing pillar={selected} base={baseOf(selected)} />}
    </group>
  );
}
