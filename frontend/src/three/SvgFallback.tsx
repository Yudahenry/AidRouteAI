import { PRIORITY_LABEL } from "../format";
import { MAP_HALF, RIVER, SEA_START_Z } from "./heightfield";
import { pillarHeight, type SituationModel } from "./model";
import { INK, LLM, MUTED, OK, PRIORITY_COLOR } from "./palette";

export type SvgFallbackProps = { model: SituationModel; selectedId: string | null; onSelect: (id: string) => void };

/** Same model, drawn flat, for devices without WebGL. The HUD beside it is unchanged. */
export function SvgFallback({ model, selectedId, onSelect }: SvgFallbackProps) {
  const at = new Map(model.pillars.map((p) => [p.clusterId, p.position]));
  const radius = (max: number) => pillarHeight(max) / 5 + 6;
  return (
    <div className="map-fallback">
      <p className="map-fallback-note" role="status">3D view isn't available on this device. Showing the 2D map.</p>
      <svg viewBox={`${-MAP_HALF} ${-MAP_HALF} ${MAP_HALF * 2} ${MAP_HALF * 2}`} role="img"
           aria-label={`Situation map, flat view. ${model.ariaLabel}`}>
        <rect x={-MAP_HALF} y={-MAP_HALF} width={MAP_HALF * 2} height={MAP_HALF * 2} fill="#dfe6da" />
        <rect x={-MAP_HALF} y={SEA_START_Z} width={MAP_HALF * 2} height={MAP_HALF - SEA_START_Z} fill="#b9cddd" />
        <polyline points={RIVER.map(([x, z]) => `${x},${z}`).join(" ")} fill="none" stroke="#7fa3c4" strokeWidth={8} />
        {model.depots.map((d) => (
          <g key={d.name}>
            <rect x={d.position.x - 10} y={d.position.z - 10} width={20} height={20} fill={MUTED} />
            <text x={d.position.x + 14} y={d.position.z + 5} fontSize={18} fill={INK}>{d.name}</text>
          </g>
        ))}
        {[...model.proposed, ...model.routes].map((r) => (
          <line key={r.planId} x1={r.fromPoint.x} y1={r.fromPoint.z} x2={r.toPoint.x} y2={r.toPoint.z}
                stroke={r.kind === "draft" ? LLM : OK} strokeWidth={4} strokeDasharray={r.kind === "draft" ? "12 8" : undefined} />
        ))}
        {model.merges.map((m) => {
          const a = at.get(m.fromClusterId), b = at.get(m.toClusterId);
          return a && b ? <line key={m.fromClusterId} x1={a.x} y1={a.z} x2={b.x} y2={b.z}
                                stroke={PRIORITY_COLOR.P0_CRITICAL} strokeWidth={4} strokeDasharray="10 7" /> : null;
        })}
        {model.pillars.map((p) => (
          <g key={p.clusterId} onClick={() => onSelect(p.clusterId)} style={{ cursor: "pointer" }}>
            <circle cx={p.position.x} cy={p.position.z} r={radius(p.people.kind === "known" ? p.people.max : 0)}
                    fill={PRIORITY_COLOR[p.priority]} fillOpacity={0.85}
                    stroke={p.clusterId === selectedId ? INK : "#fff"} strokeWidth={p.clusterId === selectedId ? 5 : 2} />
            <text x={p.position.x} y={p.position.z - 22} fontSize={18} fontWeight={600} textAnchor="middle" fill={INK}>
              {PRIORITY_LABEL[p.priority]}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}
