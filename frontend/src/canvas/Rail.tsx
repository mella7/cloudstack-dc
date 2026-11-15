import type { NodeKind } from "../types/topology";
import { DRAG_TYPE } from "./Canvas";

const PARTS: Array<{ kind: NodeKind; label: string; color: string }> = [
  { kind: "network", label: "Network", color: "var(--c-net)" },
  { kind: "vm", label: "Machine", color: "var(--silk)" },
  { kind: "internet", label: "Internet", color: "var(--c-uplink)" },
  { kind: "loadbalancer", label: "Balancer", color: "var(--c-lb)" },
  { kind: "publicip", label: "Public address", color: "var(--c-nat)" },
];

export default function Rail({ onAdd }: { onAdd: (kind: NodeKind) => void }) {
  return (
    <aside className="rail">
      <h2>Parts</h2>
      {PARTS.map((part) => (
        <button
          key={part.kind}
          className="part"
          draggable
          onDragStart={(e) => {
            e.dataTransfer.setData(DRAG_TYPE, part.kind);
            e.dataTransfer.effectAllowed = "move";
          }}
          onClick={() => onAdd(part.kind)}
          title="Drag onto the canvas, or click to add"
        >
          <i style={{ background: part.color }} />
          {part.label}
        </button>
      ))}

      <div className="legend">
        <h2 style={{ margin: "8px 0 2px" }}>Cables</h2>
        <span>
          <i style={{ background: "var(--c-uplink)" }} /> way out to the internet
        </span>
        <span>
          <i style={{ background: "var(--c-net)" }} /> machine on a network
        </span>
        <span>
          <i style={{ background: "var(--c-lb)" }} /> behind a balancer
        </span>
        <span>
          <i style={{ background: "var(--c-nat)" }} /> dedicated address
        </span>
      </div>
    </aside>
  );
}
