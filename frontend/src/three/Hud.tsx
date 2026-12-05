import { PRIORITY_LABEL, PRIORITY_NAME, VERIFICATION_LABEL, item, people, place } from "../format";
import type { Actions } from "../components/Incident";
import type { State } from "../types";
import { Legend } from "./Legend";
import type { SituationModel } from "./model";
import { UnplacedList } from "./UnplacedList";
import { peopleText } from "./model";

export type HudProps = {
  state: State;
  model: SituationModel;
  actions: Actions;
  floodLevel: number;
};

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

export function Hud({ state, model, actions, floodLevel }: HudProps) {
  const { selectedId, select: onSelect } = actions;
  return (
    <aside className="map-hud" aria-label="Map details">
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
      <p className="small muted">Illustrative flood level: {floodLevel} m. Terrain and water are synthetic, not survey data.</p>
      <Legend />
    </aside>
  );
}
