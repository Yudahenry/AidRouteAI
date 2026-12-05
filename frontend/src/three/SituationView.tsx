import { useMemo } from "react";
import type { Actions } from "../components/Incident";
import type { State } from "../types";
import { Hud } from "./Hud";
import { toSituationModel } from "./model";
import { Scene } from "./Scene";

const DEFAULT_FLOOD_M = 4;

export type SituationViewProps = {
  state: State;
  /** The 2D board's actions object: same approve path, same merge calls, same selection. */
  actions: Actions;
};

/** A second lens on /v1/state. Everything drawn comes from toSituationModel, never from its own fetch. */
export default function SituationView({ state, actions }: SituationViewProps) {
  const model = useMemo(() => toSituationModel(state), [state]);
  return (
    <div className="map-view">
      <div className="map-canvas" role="img" aria-label={`Situation map. ${model.ariaLabel}`}>
        <Scene model={model} actions={actions} floodLevel={DEFAULT_FLOOD_M} />
      </div>
      <Hud state={state} model={model} actions={actions} floodLevel={DEFAULT_FLOOD_M} />
    </div>
  );
}
