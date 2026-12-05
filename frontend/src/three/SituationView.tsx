import { Component, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Actions } from "../components/Incident";
import type { State } from "../types";
import type { Rig } from "./CameraRig";
import { Hud } from "./Hud";
import { toSituationModel } from "./model";
import { useReducedMotion } from "./motion";
import { Scene } from "./Scene";
import { SvgFallback } from "./SvgFallback";

const DEFAULT_FLOOD_M = 4;

/** `?webgl=0` forces the flat fallback, for testing it on a machine that has WebGL. */
function hasWebGL(): boolean {
  if (new URLSearchParams(window.location.search).get("webgl") === "0") return false;
  try {
    const c = document.createElement("canvas");
    return Boolean(c.getContext("webgl2") ?? c.getContext("webgl"));
  } catch {
    return false;
  }
}

/** A canvas that fails after the check (lost context, driver error) also falls back to the flat map. */
class CanvasBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

export type SituationViewProps = {
  state: State;
  /** The 2D board's actions object: same approve path, same merge calls, same selection. */
  actions: Actions;
  /** false while the 2D board is showing: the map stays mounted but renders nothing. */
  active: boolean;
};

/** A second lens on /v1/state. Everything drawn comes from toSituationModel, never from its own fetch. */
export default function SituationView({ state, actions, active }: SituationViewProps) {
  const model = useMemo(() => toSituationModel(state), [state]);
  const [webgl] = useState(hasWebGL);
  const [flood, setFlood] = useState(DEFAULT_FLOOD_M);
  const [tourLabel, setTourLabel] = useState<string | null>(null);
  const rig = useRef<Rig | null>(null);
  const reduced = useReducedMotion();
  const onTourStop = useCallback((label: string | null) => setTourLabel(label), []);
  useEffect(() => { if (!active) rig.current?.stop(); }, [active]);
  const flat = <SvgFallback model={model} selectedId={actions.selectedId} onSelect={actions.select} />;

  return (
    <div className="map-view">
      {webgl ? (
        <CanvasBoundary fallback={flat}>
          <div className="map-canvas" role="img" aria-label={`Situation map. ${model.ariaLabel}`}>
            <Scene model={model} actions={actions} floodLevel={flood} rig={rig} reduced={reduced} onTourStop={onTourStop}
                   active={active} />
          </div>
        </CanvasBoundary>
      ) : flat}
      <Hud state={state} model={model} actions={actions} flood={flood} onFlood={setFlood}
           camera={webgl ? { rig, tourLabel } : null} />
    </div>
  );
}
