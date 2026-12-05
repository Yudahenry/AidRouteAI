import { useMemo } from "react";
import type { State } from "../types";
import { Hud } from "./Hud";
import { toSituationModel } from "./model";
import { Scene } from "./Scene";

const DEFAULT_FLOOD_M = 4;

export type SituationViewProps = {
  state: State;
  selectedId: string | null;
  onSelect: (clusterId: string) => void;
};

/** A second lens on /v1/state. Everything drawn comes from toSituationModel, never from its own fetch. */
export default function SituationView({ state, selectedId, onSelect }: SituationViewProps) {
  const model = useMemo(() => toSituationModel(state), [state]);
  return (
    <div className="map-view">
      <div className="map-canvas" role="img" aria-label={`Situation map. ${model.ariaLabel}`}>
        <Scene model={model} selectedId={selectedId} onSelect={onSelect} floodLevel={DEFAULT_FLOOD_M} />
      </div>
      <Hud state={state} model={model} selectedId={selectedId} onSelect={onSelect} floodLevel={DEFAULT_FLOOD_M} />
    </div>
  );
}
