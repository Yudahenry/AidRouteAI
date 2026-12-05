import { PRIORITY_LABEL, PRIORITY_NAME, VERIFICATION_LABEL, item, people, place } from "../format";
import type { Cluster, Plan } from "../types";

export interface Actions {
  approve: (plan: Plan) => void;
  reject: (plan: Plan) => void;
  unmerge: (reportId: string) => void;
  acceptMerge: (clusterId: string) => void;
  dismissMerge: (clusterId: string) => void;
  busy: Set<string>;
  /** Shared with the 3D map, so switching views keeps the same incident in focus. */
  selectedId: string | null;
  select: (clusterId: string) => void;
}

function AiMark() {
  return <span className="ai-mark" title="Written by the language model. Check before acting.">AI draft</span>;
}

function PlanBlock({ plan, actions }: { plan: Plan; actions: Actions }) {
  const what = `${plan.quantity} ${item(plan.item)} from ${plan.post_name}`;
  if (plan.status === "APPROVED") return <p className="plan plan--approved">Approved: {what}.</p>;
  if (plan.status === "REJECTED") return <p className="plan plan--rejected">Rejected: {what}.</p>;
  const inFlight = actions.busy.has(plan.id);
  return (
    <div className="plan">
      <p className="plan-what">
        Draft dispatch: <strong className="num">{plan.quantity}</strong> {item(plan.item)} from {plan.post_name}
      </p>
      <p className="plan-why">
        {plan.planner_mode === "agent" ? <AiMark /> : <span className="rule-mark">Rule plan</span>} {plan.rationale}
      </p>
      {plan.assumptions.length > 0 && (
        <ul className="assumptions" aria-label="Assumptions">
          {plan.assumptions.map((a) => <li key={a}>{a}</li>)}
        </ul>
      )}
      <div className="actions">
        <button className="btn btn--primary" disabled={inFlight} onClick={() => actions.approve(plan)}>
          {inFlight ? "Approving…" : "Approve"}
        </button>
        <button className="btn" disabled={inFlight} onClick={() => actions.reject(plan)}>Reject</button>
      </div>
    </div>
  );
}

export function IncidentCard({ cluster, plan, actions, isNew }: {
  cluster: Cluster; plan?: Plan; actions: Actions; isNew: boolean;
}) {
  const llm = cluster.summary_source === "llm";
  const negations = cluster.reports.flatMap((r) => r.negation_hits);
  return (
    <article id={`cluster-${cluster.id}`} onClick={() => actions.select(cluster.id)}
             className={`incident incident--${PRIORITY_LABEL[cluster.priority].toLowerCase()}${isNew ? " is-new" : ""}${actions.selectedId === cluster.id ? " is-selected" : ""}`}
             aria-label={`${PRIORITY_NAME[cluster.priority]} incident, ${place(cluster.location_key)}`}>
      <header className="incident-head">
        <span className="prio">{PRIORITY_LABEL[cluster.priority]}</span>
        <h3>{place(cluster.location_key)}</h3>
        <span className="needs">{cluster.need_categories.join(", ") || "needs unknown"}</span>
      </header>
      <p className="incident-facts">
        <span className="num people">{people(cluster)}</span>
        <span className={`status status--${cluster.verification_status.toLowerCase()}`}>
          {VERIFICATION_LABEL[cluster.verification_status]}
        </span>
        <span className="muted">{cluster.reports.length} {cluster.reports.length === 1 ? "report" : "reports"}</span>
      </p>
      {cluster.summary && <p className="summary">{llm && <AiMark />} {cluster.summary}</p>}
      {negations.length > 0 && <p className="muted small">Negation detected, not escalated: “{negations.join("”, “")}”</p>}
      {cluster.clarification_questions.length > 0 && (
        <div className="questions">
          <p className="small strong">Check in the field {llm && <AiMark />}</p>
          <ul>{cluster.clarification_questions.map((q) => <li key={q}>{q}</li>)}</ul>
        </div>
      )}
      {plan && <PlanBlock plan={plan} actions={actions} />}
      <details className="reports">
        <summary>Source reports</summary>
        <ul>
          {cluster.reports.map((r) => (
            <li key={r.id}>
              <p>{r.text}</p>
              <p className="muted small">
                {r.source}
                {r.merge_reason && <> — grouped here: {r.merge_reason}</>}
              </p>
              {cluster.reports.length > 1 && (
                <button className="btn btn--quiet" disabled={actions.busy.has(r.id)} onClick={() => actions.unmerge(r.id)}>
                  Move to its own incident
                </button>
              )}
            </li>
          ))}
        </ul>
      </details>
    </article>
  );
}

/** "Never erase a victim": a possible duplicate of a critical incident stays its own card,
 *  joined to the other by a seam until a person decides. */
export function MergePair({ target, suggesting, plans, actions, isNew }: {
  target: Cluster; suggesting: Cluster; plans: Map<string, Plan>; actions: Actions; isNew: (id: string) => boolean;
}) {
  const busy = actions.busy.has(suggesting.id);
  return (
    <section className="pair" aria-label="Possible duplicate, waiting for a decision">
      <IncidentCard cluster={target} plan={plans.get(target.id)} actions={actions} isNew={isNew(target.id)} />
      <div className="seam" role="group" aria-label="Merge decision">
        <p>
          <strong>Possible duplicate.</strong> {suggesting.suggested_merge_reason}. Not merged automatically because a
          critical report is involved.
        </p>
        <div className="actions">
          <button className="btn" disabled={busy} onClick={() => actions.acceptMerge(suggesting.id)}>Merge</button>
          <button className="btn" disabled={busy} onClick={() => actions.dismissMerge(suggesting.id)}>Keep separate</button>
        </div>
      </div>
      <IncidentCard cluster={suggesting} plan={plans.get(suggesting.id)} actions={actions} isNew={isNew(suggesting.id)} />
    </section>
  );
}
