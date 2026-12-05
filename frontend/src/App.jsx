import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api, getOrCreateSessionId } from "./api";

const PRESET_REPORTS = [
  {
    label: "P0 Trapped Family",
    source: "Hotline-911",
    text: "Roof collapsed in North District near the bridge, 6 people including 2 elderly residents trapped inside needing immediate rescue.",
  },
  {
    label: "Negation Trap: No One Trapped",
    source: "Field-Scout",
    text: "Checked Central Hub shelter: no casualties reported and no one trapped, everyone is safe, just requesting 20 water bottles.",
  },
  {
    label: "Conflicting Headcount Duplicate",
    source: "Volunteer-Radio",
    text: "East Harbor shelter needs clean drinking water for 55 people after main pipe burst.",
  },
];

function formatHeadcount(minPeople, maxPeople) {
  if (minPeople === 0 && maxPeople === 0) return "0 people (unspecified)";
  if (minPeople === maxPeople) return `${minPeople} people`;
  return `${minPeople}–${maxPeople} people`;
}

function urgencyClass(urgency) {
  if (urgency === "P0_CRITICAL") return "badge badge-p0";
  if (urgency === "P1_HIGH") return "badge badge-p1";
  return "badge badge-p2";
}

function verificationClass(status) {
  switch (status) {
    case "CORROBORATED":
      return "badge badge-corroborated";
    case "SINGLE_SOURCE_READY":
      return "badge badge-ready";
    case "NEEDS_FIELD_CHECK":
      return "badge badge-check";
    case "UNVERIFIED_DRAFT":
      return "badge badge-draft";
    default:
      return "badge";
  }
}

export default function App() {
  const sessionId = useMemo(() => getOrCreateSessionId(), []);
  const [state, setState] = useState(null);
  const [dbHealthy, setDbHealthy] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  const [sourceInput, setSourceInput] = useState("Field-Reporter");
  const [textInput, setTextInput] = useState("");
  const [expandedClusters, setExpandedClusters] = useState({});

  const showToast = (msg) => {
    setToast(msg);
    setTimeout(() => setToast(""), 3500);
  };

  const refreshAll = useCallback(async () => {
    try {
      const [healthRes, stateRes] = await Promise.all([
        api.getHealth().catch(() => null),
        api.getState(),
      ]);
      setDbHealthy(Boolean(healthRes && healthRes.status === "ok"));
      setState(stateRes);
      setError("");
    } catch (err) {
      setError(err.message || "Failed to connect to backend.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const handleIngest = async (e) => {
    e.preventDefault();
    if (!textInput.trim()) return;
    setBusyAction(true);
    try {
      const res = await api.ingestReport(sourceInput.trim() || "Field-Reporter", textInput.trim());
      setTextInput("");
      showToast(
        `Ingested as ${res.gate_result.urgency_level} (${res.report.merge_status})`
      );
      await refreshAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction(false);
    }
  };

  const handlePreset = (preset) => {
    setSourceInput(preset.source);
    setTextInput(preset.text);
  };

  const handleAcceptMerge = async (clusterId) => {
    setBusyAction(true);
    try {
      await api.acceptMerge(clusterId);
      showToast(`Merged cluster #${clusterId} after coordinator approval.`);
      await refreshAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction(false);
    }
  };

  const handleUnmerge = async (reportId) => {
    setBusyAction(true);
    try {
      await api.unmergeReport(reportId);
      showToast(`Report #${reportId} split into its own cluster.`);
      await refreshAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction(false);
    }
  };

  const handleApproveDispatch = async (planId) => {
    setBusyAction(true);
    try {
      const idempotencyKey = `approve-${sessionId}-plan-${planId}`;
      await api.approveDispatch(planId, idempotencyKey);
      showToast(`Dispatch plan #${planId} approved & stock deducted atomically.`);
      await refreshAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction(false);
    }
  };

  const handleToggleOutage = async () => {
    setBusyAction(true);
    try {
      const res = await api.toggleOutage();
      showToast(res.message);
      await refreshAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction(false);
    }
  };

  const handleReset = async () => {
    setBusyAction(true);
    try {
      await api.resetSession();
      showToast(`Session ${sessionId} reset to clean demo state.`);
      await refreshAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction(false);
    }
  };

  const toggleExpand = (clusterId) => {
    setExpandedClusters((prev) => ({ ...prev, [clusterId]: !prev[clusterId] }));
  };

  const reportsByCluster = useMemo(() => {
    const map = {};
    if (!state?.reports) return map;
    for (const r of state.reports) {
      if (r.cluster_id != null) {
        if (!map[r.cluster_id]) map[r.cluster_id] = [];
        map[r.cluster_id].push(r);
      }
    }
    return map;
  }, [state]);

  const plansByCluster = useMemo(() => {
    const map = {};
    if (!state?.dispatch_plans) return map;
    for (const p of state.dispatch_plans) {
      if (!map[p.cluster_id]) map[p.cluster_id] = p;
    }
    return map;
  }, [state]);

  const postsById = useMemo(() => {
    const map = {};
    if (!state?.relief_posts) return map;
    for (const p of state.relief_posts) {
      map[p.id] = p;
    }
    return map;
  }, [state]);

  const groupedTraces = useMemo(() => {
    const groups = [];
    const byTraceId = {};
    if (!state?.traces) return groups;
    for (const t of state.traces) {
      if (!byTraceId[t.trace_id]) {
        byTraceId[t.trace_id] = {
          trace_id: t.trace_id,
          fallback_used: t.fallback_used,
          stages: [],
        };
        groups.push(byTraceId[t.trace_id]);
      }
      if (t.fallback_used) byTraceId[t.trace_id].fallback_used = true;
      byTraceId[t.trace_id].stages.push(t);
    }
    return groups.slice(0, 6);
  }, [state]);

  return (
    <div className="app-shell">
      <header className="top-header">
        <div className="header-left">
          <h1>AidRoute AI — Human-Approved Disaster Relief Triage</h1>
          <p className="subtitle">AI that never erases a victim</p>
        </div>

        <div className="header-controls">
          <span className="status-pill pill-session">
            Session: <strong>{sessionId}</strong>
          </span>
          <span className={`status-pill ${dbHealthy ? "pill-ok" : "pill-warn"}`}>
            PostgreSQL: <strong>{dbHealthy ? "Connected" : "Offline"}</strong>
          </span>
          <span
            className={`status-pill ${
              state?.outage_mode ? "pill-fallback" : "pill-ok"
            }`}
          >
            LLM:{" "}
            <strong>
              {state?.outage_mode ? "Fallback Active" : "Groq Primary"}
            </strong>
          </span>
          <button
            className={`btn ${state?.outage_mode ? "btn-amber" : "btn-outline"}`}
            onClick={handleToggleOutage}
            disabled={busyAction}
          >
            {state?.outage_mode ? "Restore LLM" : "Simulate LLM Outage"}
          </button>
          <button
            className="btn btn-danger-outline"
            onClick={handleReset}
            disabled={busyAction}
          >
            Reset My Session
          </button>
        </div>
      </header>

      {error && (
        <div className="alert-banner alert-error">
          <span>{error}</span>
          <button className="btn-link" onClick={() => setError("")}>
            Dismiss
          </button>
        </div>
      )}

      {toast && <div className="alert-banner alert-toast">{toast}</div>}

      <main className="main-grid">
        <section className="left-column">
          <div className="card ingest-card">
            <div className="card-header">
              <h2>Ingest New Field Report</h2>
              <span className="muted">
                Negation-aware gate + victim-safe deduplication
              </span>
            </div>

            <div className="preset-row">
              {PRESET_REPORTS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  className="btn btn-preset"
                  onClick={() => handlePreset(preset)}
                >
                  {preset.label}
                </button>
              ))}
            </div>

            <form onSubmit={handleIngest} className="ingest-form">
              <div className="form-row">
                <input
                  type="text"
                  className="input source-input"
                  placeholder="Source (e.g. Hotline-911)"
                  value={sourceInput}
                  onChange={(e) => setSourceInput(e.target.value)}
                />
                <input
                  type="text"
                  className="input text-input"
                  placeholder="Enter disaster field report in English..."
                  value={textInput}
                  onChange={(e) => setTextInput(e.target.value)}
                />
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={busyAction || !textInput.trim()}
                >
                  Triage Report
                </button>
              </div>
            </form>
          </div>

          <div className="queue-header">
            <h2>Triage & Dispatch Queue</h2>
            <span className="muted">
              {state?.clusters?.length || 0} active incident clusters
            </span>
          </div>

          {loading ? (
            <div className="card">Loading session state...</div>
          ) : (
            <div className="cluster-list">
              {(state?.clusters || []).map((cluster) => {
                const memberReports = reportsByCluster[cluster.id] || [];
                const plan = plansByCluster[cluster.id];
                const post = plan ? postsById[plan.post_id] : null;
                const isExpanded = !!expandedClusters[cluster.id];

                return (
                  <article
                    key={cluster.id}
                    className={`card cluster-card ${
                      cluster.urgency_level === "P0_CRITICAL"
                        ? "cluster-p0"
                        : ""
                    }`}
                  >
                    <div className="cluster-top">
                      <div className="badge-row">
                        <span className={urgencyClass(cluster.urgency_level)}>
                          {cluster.urgency_level.replace("_", " ")}
                        </span>
                        <span
                          className={verificationClass(
                            cluster.verification_status
                          )}
                        >
                          {cluster.verification_status}
                        </span>
                        <span className="badge badge-neutral">
                          {cluster.region}
                        </span>
                        <span className="badge badge-neutral">
                          {cluster.need_type}
                        </span>
                      </div>
                      <span className="cluster-id">Cluster #{cluster.id}</span>
                    </div>

                    <h3 className="cluster-title">{cluster.title}</h3>

                    <div className="cluster-metrics">
                      <div>
                        <span className="metric-label">Affected Headcount:</span>{" "}
                        <strong>
                          {formatHeadcount(
                            cluster.min_people,
                            cluster.max_people
                          )}
                        </strong>
                      </div>
                      <div>
                        <span className="metric-label">
                          Independent Sources:
                        </span>{" "}
                        <strong>{cluster.independent_source_count}</strong>
                      </div>
                    </div>

                    {cluster.suggested_merge_cluster_id && (
                      <div className="merge-suggestion-banner">
                        <div>
                          <strong>Potential Duplicate P0 Detected:</strong>{" "}
                          {cluster.suggested_merge_reason}
                        </div>
                        <button
                          className="btn btn-amber"
                          onClick={() => handleAcceptMerge(cluster.id)}
                          disabled={busyAction}
                        >
                          Accept Merge into #{cluster.suggested_merge_cluster_id}
                        </button>
                      </div>
                    )}

                    {cluster.clarification_question && (
                      <div className="clarification-box">
                        <strong>Field Follow-Up Question:</strong>{" "}
                        {cluster.clarification_question}
                      </div>
                    )}

                    {plan && (
                      <div className="dispatch-box">
                        <div className="dispatch-info">
                          <div className="dispatch-title">
                            Recommended Dispatch Plan #{plan.id}{" "}
                            {plan.used_fallback && (
                              <span className="badge badge-draft">
                                Fallback Draft
                              </span>
                            )}
                          </div>
                          <div className="dispatch-details">
                            <span>
                              <strong>Relief Post:</strong>{" "}
                              {post ? post.name : `Post #${plan.post_id}`}
                            </span>
                            <span>
                              <strong>Allocated:</strong>{" "}
                              {Object.entries(plan.allocated_items_json || {})
                                .filter(([, qty]) => qty > 0)
                                .map(([k, qty]) => `${k.replace("_", " ")}: ${qty}`)
                                .join(" · ") || "None"}
                            </span>
                          </div>
                        </div>
                        <button
                          className={`btn ${
                            plan.decision_status === "APPROVED"
                              ? "btn-approved"
                              : "btn-primary"
                          }`}
                          onClick={() => handleApproveDispatch(plan.id)}
                          disabled={
                            busyAction || plan.decision_status === "APPROVED"
                          }
                        >
                          {plan.decision_status === "APPROVED"
                            ? "Approved & Dispatched"
                            : "Approve & Dispatch Stock"}
                        </button>
                      </div>
                    )}

                    <div className="reports-drawer">
                      <button
                        type="button"
                        className="btn-link"
                        onClick={() => toggleExpand(cluster.id)}
                      >
                        {isExpanded ? "▾" : "▸"} Merged Reports & Reasons (
                        {memberReports.length})
                      </button>

                      {isExpanded && (
                        <ul className="report-list">
                          {memberReports.map((rep) => (
                            <li key={rep.id} className="report-item">
                              <div className="report-meta">
                                <strong>
                                  Report #{rep.id} ({rep.source})
                                </strong>
                                <span className="badge badge-neutral">
                                  {rep.merge_status}
                                </span>
                                {memberReports.length > 1 && (
                                  <button
                                    className="btn btn-small"
                                    onClick={() => handleUnmerge(rep.id)}
                                    disabled={busyAction}
                                  >
                                    Unmerge
                                  </button>
                                )}
                              </div>
                              <p className="report-text">{rep.text}</p>
                              {rep.merge_reason && (
                                <p className="report-reason">
                                  Reason: {rep.merge_reason}
                                </p>
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <aside className="right-column">
          <div className="card">
            <div className="card-header">
              <h2>Relief Post Stock</h2>
              <span className="muted">Atomic row-locked inventory</span>
            </div>
            <div className="stock-list">
              {(state?.relief_posts || []).map((post) => (
                <div key={post.id} className="stock-card">
                  <div className="stock-title">
                    <strong>{post.name}</strong>
                    <span className="muted">{post.region}</span>
                  </div>
                  <div className="stock-grid">
                    <div>
                      <span>Food</span>
                      <strong>{post.food_packs}</strong>
                    </div>
                    <div>
                      <span>Water (L)</span>
                      <strong>{post.water_liters}</strong>
                    </div>
                    <div>
                      <span>Medical</span>
                      <strong>{post.medical_kits}</strong>
                    </div>
                    <div>
                      <span>Rescue</span>
                      <strong>{post.rescue_units}</strong>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h2>Agent Execution Trace</h2>
              <span className="muted">Stage-by-stage audit log</span>
            </div>
            <div className="trace-list">
              {groupedTraces.length === 0 ? (
                <p className="muted">
                  Submit a report to inspect live agent execution traces.
                </p>
              ) : (
                groupedTraces.map((group) => (
                  <div key={group.trace_id} className="trace-group">
                    <div className="trace-group-header">
                      <code>{group.trace_id}</code>
                      {group.fallback_used && (
                        <span className="badge badge-draft">Fallback</span>
                      )}
                    </div>
                    {group.stages
                      .slice()
                      .reverse()
                      .map((st) => (
                        <div key={st.id} className="trace-stage">
                          <div className="trace-stage-top">
                            <strong>{st.stage}</strong>
                            <span className="muted">{st.duration_ms} ms</span>
                          </div>
                          <pre className="trace-json">
                            {JSON.stringify(
                              {
                                input: st.input_summary,
                                output: st.output_summary,
                                fallback_used: st.fallback_used,
                              },
                              null,
                              2
                            )}
                          </pre>
                        </div>
                      ))}
                  </div>
                ))
              )}
            </div>
          </div>
        </aside>
      </main>
    </div>
  );
}
