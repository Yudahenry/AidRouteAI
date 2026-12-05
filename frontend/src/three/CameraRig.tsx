import type { MapControls } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { type ComponentRef, type RefObject, useEffect, useRef } from "react";
import { Vector3 } from "three";
import { FOCUS_MS, STOP_MS, type TourStop } from "./camera";
import type { Point } from "./model";

export type Controls = ComponentRef<typeof MapControls>;

/** Imperative handle the HTML HUD uses to drive the camera that lives inside the canvas. */
export type Rig = {
  focus: (target: Point, distance: number) => void;
  tour: (stops: TourStop[]) => void;
  stop: () => void;
};

type Move = { fromPos: Vector3; toPos: Vector3; fromTarget: Vector3; toTarget: Vector3; start: number };

export type CameraRigProps = {
  rig: RefObject<Rig | null>;
  controls: RefObject<Controls | null>;
  heightAt: (x: number, z: number) => number;
  reduced: boolean;
  onTourStop: (label: string | null) => void;
};

const easeInOut = (t: number) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);
const INPUTS = ["pointerdown", "wheel", "keydown"] as const;

export function CameraRig({ rig, controls, heightAt, reduced, onTourStop }: CameraRigProps) {
  const camera = useThree((s) => s.camera);
  const invalidate = useThree((s) => s.invalidate);
  const move = useRef<Move | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const tourStop = useRef(onTourStop);
  tourStop.current = onTourStop;

  useEffect(() => {
    const cancel = () => stop();
    const unlisten = () => INPUTS.forEach((e) => window.removeEventListener(e, cancel, true));
    const listen = () => window.setTimeout(() => INPUTS.forEach((e) => window.addEventListener(e, cancel, true)), 0);

    function stop() {
      window.clearTimeout(timer.current);
      move.current = null;
      unlisten();
      tourStop.current(null);
    }

    function focus(target: Point, distance: number) {
      const c = controls.current;
      if (!c) return;
      const toTarget = new Vector3(target.x, heightAt(target.x, target.z), target.z);
      const dir = camera.position.clone().sub(c.target).normalize();
      const toPos = toTarget.clone().addScaledVector(dir, distance);
      if (reduced) {
        camera.position.copy(toPos);
        c.target.copy(toTarget);
        c.update();
        invalidate();
        return;
      }
      move.current = { fromPos: camera.position.clone(), toPos, fromTarget: c.target.clone(), toTarget,
                       start: performance.now() };
      invalidate();
    }

    rig.current = {
      focus: (target, distance) => { stop(); focus(target, distance); listen(); },
      tour: (stops) => {
        stop();
        const step = (i: number) => {
          const s = stops[i];
          if (!s) { stop(); return; }
          tourStop.current(`${s.label} (${i + 1} of ${stops.length})`);
          focus(s.target, s.distance);
          timer.current = window.setTimeout(() => step(i + 1), STOP_MS);
        };
        step(0);
        listen();
      },
      stop,
    };
    return () => { stop(); rig.current = null; };
  }, [camera, controls, heightAt, invalidate, reduced, rig]);

  useFrame(() => {
    const m = move.current, c = controls.current;
    if (!m || !c) return;
    const t = Math.min(1, (performance.now() - m.start) / FOCUS_MS);
    const k = easeInOut(t);
    camera.position.lerpVectors(m.fromPos, m.toPos, k);
    c.target.lerpVectors(m.fromTarget, m.toTarget, k);
    c.update();
    if (t < 1) invalidate();
    else move.current = null;
  });
  return null;
}
