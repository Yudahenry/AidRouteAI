import { PRIORITY_LABEL, VERIFICATION_LABEL } from "../format";
import { peopleText, type Unplaced } from "./model";

export type UnplacedListProps = { items: Unplaced[]; selectedId: string | null; onSelect: (id: string) => void };

/** Incidents with no known location are never dropped from the map view: they are listed here. */
export function UnplacedList({ items, selectedId, onSelect }: UnplacedListProps) {
  return (
    <section aria-labelledby="map-unplaced">
      <h3 id="map-unplaced">Unplaced: {items.length}</h3>
      {items.length === 0 ? <p className="muted small">Every incident has a location on the map.</p> : (
        <ul className="map-list">
          {items.map((u) => (
            <li key={u.clusterId}>
              <button className="map-item" aria-pressed={u.clusterId === selectedId} onClick={() => onSelect(u.clusterId)}>
                <span className={`prio prio--${PRIORITY_LABEL[u.priority].toLowerCase()}`}>{PRIORITY_LABEL[u.priority]}</span>
                {" "}{peopleText(u.people)} · {VERIFICATION_LABEL[u.status]}
                <span className="muted small block">{u.reportTexts[0] ?? ""}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
