import { Html, QuadraticBezierLine } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import { type Mesh, QuadraticBezierCurve3, Vector3 } from "three";
import type { ProposedRoute, Route } from "./model";
import { MOTION, useReducedMotion } from "./motion";
import { LLM, OK } from "./palette";

export type RoutesProps = {
  routes: Route[];
  proposed: ProposedRoute[];
  heightAt: (x: number, z: number) => number;
};

const DEPOT_TOP = 16;

function curveOf(r: Route | ProposedRoute, heightAt: RoutesProps["heightAt"]) {
  const start = new Vector3(r.fromPoint.x, heightAt(r.fromPoint.x, r.fromPoint.z) + DEPOT_TOP, r.fromPoint.z);
  const end = new Vector3(r.toPoint.x, heightAt(r.toPoint.x, r.toPoint.z) + 3, r.toPoint.z);
  const mid = start.clone().lerp(end, 0.5);
  mid.y = Math.max(start.y, end.y) + 30 + start.distanceTo(end) * 0.2;
  return new QuadraticBezierCurve3(start, mid, end);
}

/** One trip along a freshly approved route; it moves a ref, never React state. */
function Marker({ curve }: { curve: QuadraticBezierCurve3 }) {
  const mesh = useRef<Mesh>(null);
  const started = useRef<number | null>(null);
  useFrame(({ clock, invalidate }) => {
    const m = mesh.current;
    if (!m || !m.visible) return;
    started.current ??= clock.getElapsedTime();
    const t = (clock.getElapsedTime() - started.current) / (MOTION.routeMarkerMs / 1000);
    if (t >= 1) { m.visible = false; invalidate(); return; }
    m.position.copy(curve.getPoint(t));
    invalidate();
  });
  return (
    <mesh ref={mesh} position={curve.v0}>
      <sphereGeometry args={[4, 12, 8]} />
      <meshBasicMaterial color={OK} />
    </mesh>
  );
}

export function Routes({ routes, proposed, heightAt }: RoutesProps) {
  const reduced = useReducedMotion();
  // routes already approved when the map opened do not replay their trip
  const seen = useRef<Set<string> | null>(null);
  seen.current ??= new Set(routes.map((r) => r.planId));

  return (
    <group>
      {[...proposed, ...routes].map((r) => {
        const curve = curveOf(r, heightAt);
        const label = curve.getPoint(0.5);
        const draft = r.kind === "draft";
        const fresh = !draft && !seen.current?.has(r.planId);
        return (
          <group key={r.planId}>
            <QuadraticBezierLine start={curve.v0} mid={curve.v1} end={curve.v2} color={draft ? LLM : OK}
                                 lineWidth={draft ? 2.5 : 3.5} dashed={draft} dashSize={6} gapSize={4} />
            <Html position={label} center zIndexRange={[15, 0]} className="map-label-anchor">
              <span className={`map-route map-route--${r.kind}`} aria-hidden="true">{r.label}</span>
            </Html>
            {fresh && !reduced && <Marker curve={curve} />}
          </group>
        );
      })}
    </group>
  );
}
