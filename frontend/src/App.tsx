import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, api } from "./api";
import { approvePlan } from "./approve";
import { IncidentCard, MergePair, type Actions } from "./components/Incident";
import { item, place } from "./format";
import { sessionId } from "./session";
import type { Cluster, Health, Plan, State } from "./types";

const POLL_MS = 5000;

// three.js only loads when someone opens the map; hovering or focusing the tab starts the download early
const loadSituationView = () => import("./three/SituationView");
const SituationView = lazy(loadSituationView);

type View = "board" | "map";

type Toast = { kind: "ok" | "error"; text: string } | null;

function pickPlan(plans: Plan[]): Map<string, Plan> {
  // per cluster: the open draft wins, then the approval, then the latest rejection
  const rank = { DRAFT: 0, APPROVED: 1, REJECTED: 2 } as const;
  const out = new Map<string, Plan>();
  for (const p of plans) {
    const cur = out.get(p.cluster_id);
    if (!cur || rank[p.status] < rank[cur.status]) out.set(p.cluster_id, p);
  }
  return out;
}

function Queue({ clusters, plans, actions, isNew }: {
  clusters: Cluster[]; plans: Map<string, Plan>; actions: Actions; isNew: (id: string) => boolean;
}) {
  const byId = new Map(clusters.map((c) => [c.id, c]));
  const shown = new Set<string>();
  const rows: ReactNode[] = [];
  for (const c of clusters) {
    if (shown.has(c.id)) continue;
    const suggesting = clusters.find(
      (o) => o.suggested_merge_cluster_id === c.id && !shown.has(o.id) && o.id !== c.id,
    );
    const target = c.suggested_merge_cluster_id ? byId.get(c.suggested_merge_cluster_id) : undefined;
    if (suggesting) {
      shown.add(c.id).add(suggesting.id);
      rows.push(<MergePair key={c.id} target={c} suggesting={suggesting} plans={plans} actions={actions} isNew={isNew} />);
    } else if (target && !shown.has(target.id)) {
      shown.add(c.id).add(target.id);
      rows.push(<MergePair key={c.id} target={target} suggesting={c} plans={plans} actions={actions} isNew={isNew} />);
    } else {
      shown.add(c.id);
      rows.push(<IncidentCard key={c.id} cluster={c} plan={plans.get(c.id)} actions={actions} isNew={isNew(c.id)} />);
    }
  }
  return <div className="queue-list">{rows}</div>;
}

export function App() {
  const [state, setState] = useState<State | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState<Set<string>>(new Set());
  const [toast, setToast] = useState<Toast>(null);
  const [text, setText] = useState("");
  const [source, setSource] = useState("");
  const [view, setView] = useState<View>("board");
  // once opened, the map stays mounted (hidden, render loop paused): unmounting drei's Html overlays
  // under React 19 throws removeChild errors, and keeping it also keeps the camera where you left it
  const [mapOpened, setMapOpened] = useState(false);
  if (view === "map" && !mapOpened) setMapOpened(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const seen = useRef<Set<string> | null>(null);

  const refresh = useCallback(async () => {
    try {
      setState(await api.state());
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : "Could not load the board.");
    }
  }, []);

  useEffect(() => {
    refresh();
    api.health().then(setHealth).catch(() => setHealth(null));
    const t = setInterval(refresh, POLL_MS);
    return () => clearInterval(t);
  }, [refresh]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(t);
  }, [toast]);

  // cards slide in only when they appear after the first load
  const known = seen.current;
  const isNew = (id: string) => known !== null && !known.has(id);
  useEffect(() => {
    if (state) seen.current = new Set(state.clusters.map((c) => c.id));
  }, [state]);

  const run = useCallback(async (key: string, fn: () => Promise<unknown>, ok?: (r: any) => string) => {
    setBusy((b) => new Set(b).add(key));
    try {
      const r = await fn();
      if (ok) setToast({ kind: "ok", text: ok(r) });
      return true;
    } catch (e) {
      setToast({ kind: "error", text: e instanceof ApiError ? e.message : "Something went wrong. Try again." });
      return false;
    } finally {
      setBusy((b) => {
        const n = new Set(b);
        n.delete(key);
        return n;
      });
      refresh();
    }
  }, [refresh]);

  const actions: Actions = useMemo(() => ({
    busy,
    selectedId,
    select: setSelectedId,
    approve: (plan) => {
      setBusy((b) => new Set(b).add(plan.id));
      approvePlan(plan.id) // same path, same Idempotency-Key rules, in the 2D board and the 3D map
        .then((r) => setToast({ kind: "ok", text: r.message }))
        .catch((e) => {
          setToast({ kind: "error", text: e instanceof ApiError ? e.message : "Approval failed. Try again." });
        })
        .finally(() => {
          setBusy((b) => {
            const n = new Set(b);
            n.delete(plan.id);
            return n;
          });
          refresh();
        });
    },
    reject: (plan) => run(plan.id, () => api.reject(plan.id),
      () => `Rejected — ${plan.quantity} ${item(plan.item)} from ${plan.post_name}. No stock moved.`),
    unmerge: (id) => run(id, () => api.unmerge(id), () => "Moved to its own incident. Counts recomputed."),
    acceptMerge: (id) => run(id, () => api.acceptMerge(id), () => "Merged. People range and plan recomputed."),
    dismissMerge: (id) => run(id, () => api.dismissMerge(id), () => "Kept as separate incidents."),
  }), [busy, refresh, run, selectedId]);

  useEffect(() => {
    if (view === "board" && selectedId) document.getElementById(`cluster-${selectedId}`)?.scrollIntoView({ block: "center" });
  }, [view, selectedId]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const ok = await run("submit", () => api.submitReport(text.trim(), source.trim() || "console"),
      (r) => `Report triaged as ${r.cluster.priority.slice(0, 2)} for ${place(r.cluster.location_key)}.`);
    if (ok) setText("");
  };

  const llmLive = health?.llm_mode === "live" && !state?.outage;
  const plans = useMemo(() => pickPlan(state?.plans ?? []), [state]);
  const postsByName = useMemo(() => {
    const m = new Map<string, State["posts"]>();
    for (const p of state?.posts ?? []) m.set(p.name, [...(m.get(p.name) ?? []), p]);
    return m;
  }, [state]);

  return (
    <div className="app" data-testid="app" data-loaded={state ? "true" : "false"}>
      <header className="topbar">
        <h1>AidRoute AI</h1>
        <span className="muted small" title="Your demo data is isolated to this browser tab.">
          session {sessionId().slice(0, 8)}
        </span>
        <div className="topbar-actions">
          <button className={`llm-toggle ${llmLive ? "is-live" : "is-outage"}`}
                  aria-pressed={!!state?.outage}
                  title="Simulate an LLM outage for this session"
                  disabled={busy.has("outage")}
                  onClick={() => run("outage", api.toggleOutage, (r) =>
                    r.outage ? "LLM outage simulated. Rule fallback takes over." : "LLM back on.")}>
            <span className="dot" aria-hidden="true" />
            {llmLive ? "LLM: live" : "LLM: outage (rule fallback)"}
          </button>
          <button className="btn" disabled={busy.has("demo")}
                  onClick={() => run("demo", api.seedDemo, (r) => `Loaded ${r.submitted} demo reports.`)}>
            {busy.has("demo") ? "Loading demo…" : "Load demo"}
          </button>
          <button className="btn" disabled={busy.has("reset")}
                  onClick={() => run("reset", api.reset, () => "Session reset. Stock restored.")}>Reset</button>
        </div>
      </header>

      <nav className="view-toggle" aria-label="View">
        <button aria-pressed={view === "board"} onClick={() => setView("board")}>2D board</button>
        <button aria-pressed={view === "map"} onClick={() => setView("map")}
                onMouseEnter={loadSituationView} onFocus={loadSituationView}>3D map</button>
      </nav>

      {mapOpened && (
        <div hidden={view !== "map"}>
          <Suspense fallback={<p className="map-loading">Loading the 3D map…</p>}>
            {state ? <SituationView state={state} actions={actions} active={view === "map"} />
                   : <p className="map-loading">{loadError ?? "Loading the board…"}</p>}
          </Suspense>
        </div>
      )}
      {view === "board" && (
      <main className="board">
        <aside className="col col--left">
          <section aria-labelledby="new-report">
            <h2 id="new-report">New report</h2>
            <form onSubmit={submit} className="report-form">
              <label htmlFor="report-text">What is happening, where, and how many people?</label>
              <textarea id="report-text" rows={5} maxLength={2000} required value={text}
                        onChange={(e) => setText(e.target.value)}
                        placeholder="Riverside: 5 people trapped on a roof, water rising" />
              <label htmlFor="report-source">Source</label>
              <input id="report-source" maxLength={120} value={source} onChange={(e) => setSource(e.target.value)}
                     placeholder="hotline-07" />
              <button className="btn btn--primary" disabled={busy.has("submit") || !text.trim()}>
                {busy.has("submit") ? "Triaging…" : "Submit report"}
              </button>
            </form>
          </section>
          <section aria-labelledby="posts">
            <h2 id="posts">Relief posts</h2>
            {[...postsByName.entries()].map(([name, rows]) => (
              <table key={name} className="stock">
                <caption>{name} <span className="muted">{place(rows[0]?.location_key ?? null)}</span></caption>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.id}><th scope="row">{item(p.item)}</th><td className="num">{p.quantity}</td></tr>
                  ))}
                </tbody>
              </table>
            ))}
          </section>
        </aside>

        <section className="col col--queue" aria-labelledby="queue">
          <h2 id="queue">Incident queue</h2>
          {loadError && <p className="error-line" role="alert">{loadError}</p>}
          {state && state.clusters.length === 0 && (
            <p className="empty">No reports yet. Submit one or load the demo scenario.</p>
          )}
          {state && <Queue clusters={state.clusters} plans={plans} actions={actions} isNew={isNew} />}
        </section>

        <aside className="col col--trace" aria-labelledby="trace">
          <h2 id="trace">Agent trace</h2>
          <ol className="trace" reversed>
            {(state?.traces ?? []).slice(0, 60).map((t) => (
              <li key={t.id} className={t.error ? "has-error" : undefined}>
                <span className="stage">{t.stage}</span>
                <span className="num muted">{t.latency_ms} ms</span>
                {t.tool_name && <span className="tool">tool: {t.tool_name}</span>}
                {t.model && <span className="model">{t.model}</span>}
                {t.error && <span className="err">{t.error}</span>}
              </li>
            ))}
          </ol>
        </aside>
      </main>
      )}

      <footer className="footer">
        Synthetic demo data, created and labeled by the AidRoute team. Every dispatch needs a human approval.
      </footer>

      <div className="toast-region" aria-live="polite">
        {toast && <p className={`toast toast--${toast.kind}`}>{toast.text}</p>}
      </div>
    </div>
  );
}
