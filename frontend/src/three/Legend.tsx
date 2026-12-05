import { PRIORITY_COLOR, STATUS_CAP } from "./palette";
import { PRIORITY_LABEL, PRIORITY_NAME } from "../format";
import type { Priority, Verification } from "../types";

const PRIORITIES: Priority[] = ["P0_CRITICAL", "P1_HIGH", "P2_STANDARD"];
const STATUSES: Verification[] = ["CORROBORATED", "SINGLE_SOURCE_READY", "NEEDS_FIELD_CHECK", "UNVERIFIED_DRAFT"];

export function Legend() {
  return (
    <section className="map-legend" aria-labelledby="map-legend">
      <h3 id="map-legend">How to read the map</h3>
      <ul>
        {PRIORITIES.map((p) => (
          <li key={p}><span className="swatch" style={{ background: PRIORITY_COLOR[p] }} />
            {PRIORITY_LABEL[p]} {PRIORITY_NAME[p].toLowerCase()}</li>
        ))}
        <li>Solid core: fewest people reported. Ghost shell: most.</li>
        {STATUSES.map((s) => <li key={s}>{STATUS_CAP[s]}</li>)}
        <li>Grey box: relief post and its stock</li>
      </ul>
    </section>
  );
}
