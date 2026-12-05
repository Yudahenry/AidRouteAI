import { PRIORITY_LABEL, PRIORITY_NAME, VERIFICATION_LABEL, item, people, place } from "../format";
import type { RefObject } from "react";
import type { Actions } from "../components/Incident";
import type { State } from "../types";
import { Legend } from "./Legend";
import type { SituationModel } from "./model";
import { UnplacedList } from "./UnplacedList";
import { peopleText } from "./model";
import { CLOSE, focusP0, tourStops } from "./camera";
import type { Rig } from "./CameraRig";

export type HudProps = {
  state: State;
  model: SituationModel;
  actions: Actions;
  flood: number;
  onFlood: (meters: number) => void;
  /** null when the flat fallback is showing: there is no camera to drive. */
  camera: { rig: RefObject<Rig | null>; tourLabel: string | null } | null;
};

function CameraControls({ model, actions, camera }: Pick<HudProps, "model" | "actions"> & {
  camera: NonNullable<HudProps["camera"]>;
}) {
  const p0 = focusP0(model, actions.selectedId);
  const touring = camera.tourLabel !== null;
  return (
    <section aria-labelledby="map-camera">
      <h3 id="map-camera">Camera</h3>
      <div className="actions">
        <button className="btn" disabled={!p0} onClick={() => p0 && camera.rig.current?.focus(p0, CLOSE)}>Focus P0</button>
        <button className="btn" aria-pressed={touring}
                onClick={() => (touring ? camera.rig.current?.stop() : camera.rig.current?.tour(tourStops(model)))}>
          {touring ? "Stop tour" : "Play tour"}
        </button>
      </div>
      <p className="small muted" aria-live="polite">{camera.tourLabel ?? "Drag to pan. Scroll or pinch to zoom. Right-drag or two-finger drag to tilt."}</p>
    </section>
  );
}

function Selected({ state, actions }: Pick<HudProps, "state" | "actions">) {
  const c = state.clusters.find((x) => x.id === actions.selectedId);
  if (!c) return <p className="muted small">Select an incident on the map or in the list.</p>;
  const plans = state.plans.filter((p) => p.cluster_id === c.id && p.status !== "REJECTED");
  return (
    <div className={`map-selected incident--${PRIORITY_LABEL[c.priority].toLowerCase()}`}>
      <p><span className="prio">{PRIORITY_LABEL[c.priority]}</span> {PRIORITY_NAME[c.priority]} · {place(c.location_key)}</p>
      <p className="num people">{people(c)}</p>
      <p className={`status status--${c.verification_status.toLowerCase()}`}>{VERIFICATION_LABEL[c.verification_status]}</p>
      <p className="needs">{c.need_categories.join(", ") || "needs unknown"}</p>
      {c.summary && (
        <p className="summary small">
          {c.summary_source === "llm" ? <span className="ai-mark">AI draft</span> : <span className="rule-mark">Rule summary</span>}
          {" "}{c.summary}
        </p>
      )}
      {plans.map((p) => (
        <div key={p.id}>
          <p className={p.status === "APPROVED" ? "plan--approved small" : "small"}>
            {p.status === "APPROVED" ? "Approved" : p.planner_mode === "agent" ? "AI draft" : "Rule draft"}:{" "}
            <span className="num">{p.quantity}</span> {item(p.item)} from {p.post_name}
          </p>
          {p.status === "DRAFT" && (
            <div className="actions">
              <button className="btn btn--primary" disabled={actions.busy.has(p.id)} onClick={() => actions.approve(p)}>
                {actions.busy.has(p.id) ? "Approving…" : "Approve"}
              </button>
              <button className="btn" disabled={actions.busy.has(p.id)} onClick={() => actions.reject(p)}>Reject</button>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

/** The flat fallback and narrow screens have no floating seam, so the same decision is offered here. */
function MergeDecisions({ model, actions, narrowOnly }: Pick<HudProps, "model" | "actions"> & { narrowOnly: boolean }) {
  if (model.merges.length === 0) return null;
  return (
    <section aria-labelledby="map-merges" className={narrowOnly ? "map-narrow-only" : undefined}>
      <h3 id="map-merges">Possible duplicates: {model.merges.length}</h3>
      {model.merges.map((m) => (
        <div key={m.fromClusterId} className="map-seam" role="group" aria-label="Merge decision">
          <p><strong>Possible duplicate.</strong> {m.reason}</p>
          <div className="map-seam-actions">
            <button className="btn" disabled={actions.busy.has(m.fromClusterId)} onClick={() => actions.acceptMerge(m.fromClusterId)}>Merge</button>
            <button className="btn" disabled={actions.busy.has(m.fromClusterId)} onClick={() => actions.dismissMerge(m.fromClusterId)}>Keep separate</button>
          </div>
        </div>
      ))}
    </section>
  );
}

export function Hud({ state, model, actions, flood, onFlood, camera }: HudProps) {
  const { selectedId, select: onSelect } = actions;
  return (
    <aside className="map-hud" aria-label="Map details">
      {camera && <CameraControls model={model} actions={actions} camera={camera} />}
      <MergeDecisions model={model} actions={actions} narrowOnly={camera !== null} />
      <section aria-labelledby="map-selected">
        <h3 id="map-selected">Selected incident</h3>
        <Selected state={state} actions={actions} />
      </section>
      <section aria-labelledby="map-incidents">
        <h3 id="map-incidents">On the map: {model.pillars.length}</h3>
        <ul className="map-list">
          {model.pillars.map((p) => (
            <li key={p.clusterId}>
              <button className="map-item" aria-pressed={p.clusterId === selectedId} onClick={() => onSelect(p.clusterId)}>
                <span className={`prio prio--${PRIORITY_LABEL[p.priority].toLowerCase()}`}>{PRIORITY_LABEL[p.priority]}</span>
                {" "}{p.location.name} · {peopleText(p.people)}
              </button>
            </li>
          ))}
        </ul>
      </section>
      <UnplacedList items={model.unplaced} selectedId={selectedId} onSelect={onSelect} />
      {camera && <section className="map-flood">
        <label htmlFor="map-flood"><strong>Illustrative flood level: <span className="num">{flood}</span> m</strong></label>
        <input id="map-flood" type="range" min={0} max={12} step={0.5} value={flood}
               onChange={(e) => onFlood(Number(e.target.value))} />
        <p className="small muted">Not a forecast. Terrain and water are synthetic, not survey data.</p>
      </section>}
      <Legend />
    </aside>
  );
}
