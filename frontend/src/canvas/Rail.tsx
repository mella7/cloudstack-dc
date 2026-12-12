import { KindIcon, KIND_NAME } from "../lib/icons";
import type { NodeKind } from "../types/topology";
import { DRAG_TYPE } from "./Canvas";

const PARTS: NodeKind[] = ["network", "vm", "internet", "loadbalancer", "publicip"];

/** Cable colours are the only colour on the sheet, so the key stays in view. */
const CABLES: Array<[string, string]> = [
  ["uplink", "To the internet"],
  ["net", "Machine on a network"],
  ["lb", "Behind a balancer"],
  ["nat", "Dedicated address"],
];

export default function Rail({ onAdd }: { onAdd: (kind: NodeKind) => void }) {
  return (
    <aside className="rail">
      <h2>Parts</h2>
      <div className="parts">
        {PARTS.map((kind) => (
          <button
            key={kind}
            className="part"
            draggable
            onDragStart={(e) => {
              e.dataTransfer.setData(DRAG_TYPE, kind);
              e.dataTransfer.effectAllowed = "move";
            }}
            onClick={() => onAdd(kind)}
            title="Drag onto the sheet, or click to add"
          >
            <KindIcon kind={kind} />
            {KIND_NAME[kind]}
          </button>
        ))}
      </div>

      <div className="legend">
        <h2>Cables</h2>
        {CABLES.map(([cable, label]) => (
          <span key={cable}>
            <i className={`swatch cable-${cable}`} aria-hidden="true" />
            {label}
          </span>
        ))}
      </div>
    </aside>
  );
}
