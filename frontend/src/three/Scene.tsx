import { MapControls, Stats } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { type RefObject, useCallback, useMemo, useRef } from "react";
import type { Actions } from "../components/Incident";
import { CameraRig, type Controls, type Rig } from "./CameraRig";
import { Depots } from "./Depots";
import { FloodPlane } from "./FloodPlane";
import type { SituationModel } from "./model";
import { Pillars } from "./Pillars";
import { Routes } from "./Routes";
import { Seam } from "./Seam";
import { Terrain } from "./Terrain";
import { terrainHeight, type Anchor } from "./heightfield";
import type { MapLocation } from "../types";

const deg = (d: number) => (d * Math.PI) / 180;
const DEBUG = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("debug") === "1";

export type SceneProps = {
  model: SituationModel;
  actions: Actions;
  floodLevel: number;
  rig: RefObject<Rig | null>;
  reduced: boolean;
  onTourStop: (label: string | null) => void;
  active: boolean;
};

/** Anchors change only when a new location appears, so a 5 s poll never rebuilds the terrain. */
function useAnchors(model: SituationModel): Anchor[] {
  const locations = new Map<string, MapLocation>();
  for (const p of model.pillars) locations.set(p.location.key, p.location);
  for (const d of model.depots) locations.set(d.location.key, d.location);
  const key = [...locations.keys()].sort().join("|");
  // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the location set, not the object identity
  return useMemo(() => [...locations.values()].map(({ x, z, elevation }) => ({ x, z, elevation })), [key]);
}

export function Scene({ model, actions, floodLevel, rig, reduced, onTourStop, active }: SceneProps) {
  const controls = useRef<Controls>(null);
  const anchors = useAnchors(model);
  const heightAt = useCallback((x: number, z: number) => Math.max(terrainHeight(x, z, anchors), 0), [anchors]);
  const baseOf = useCallback((o: { position: { x: number; z: number } }) => heightAt(o.position.x, o.position.z), [heightAt]);

  return (
    <Canvas frameloop={active ? "demand" : "never"} dpr={[1, 1.75]} camera={{ position: [240, 480, 640], fov: 40, near: 5, far: 4000 }}
            gl={{ antialias: true }}>
      <color attach="background" args={["#e9eef2"]} />
      <hemisphereLight args={["#ffffff", "#9aa6b7", 1.4]} />
      <directionalLight position={[300, 600, 200]} intensity={1.6} />
      <Terrain anchors={anchors} />
      <FloodPlane level={floodLevel} />
      <Pillars pillars={model.pillars} baseOf={baseOf} selectedId={actions.selectedId} onSelect={actions.select} />
      <Seam merges={model.merges} pillars={model.pillars} baseOf={baseOf} actions={actions} />
      <Routes routes={model.routes} proposed={model.proposed} heightAt={heightAt} />
      <Depots depots={model.depots} baseOf={baseOf} />
      <MapControls ref={controls} makeDefault target={[0, 0, 40]} minPolarAngle={deg(20)} maxPolarAngle={deg(65)}
                   minDistance={150} maxDistance={1500} enableDamping={false} />
      <CameraRig rig={rig} controls={controls} heightAt={heightAt} reduced={reduced} onTourStop={onTourStop} />
      {DEBUG && <Stats />}
    </Canvas>
  );
}
