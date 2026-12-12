import { useId } from "react";
import { fromTopology } from "../lib/topology";
import type { Layout, NodeKind, Topology, TopologyNode } from "../types/topology";

/** A small, static drawing of a topology: the same plates and colour-coded
 * cables as the canvas, at the size of a thumbnail. Drawn in the canvas's
 * own coordinates and scaled by the viewBox, so a project looks the same
 * here as it does when opened. */

const SIZE: Record<NodeKind, { w: number; h: number }> = {
  internet: { w: 210, h: 84 },
  network: { w: 200, h: 88 },
  vm: { w: 200, h: 118 },
  loadbalancer: { w: 200, h: 100 },
  publicip: { w: 200, h: 72 },
};

interface Props {
  topology: Topology;
  layout?: Layout;
  /** Names on the plates. Off for the smallest sizes, where they would be noise. */
  labels?: boolean;
  className?: string;
  title?: string;
}

/** The second line on a labelled plate, the same facts the canvas leads with. */
function subline(n: TopologyNode): string {
  switch (n.kind) {
    case "network":
      return n.cidr ?? "";
    case "vm":
      return n.init && n.init !== "none" ? n.init : "machine";
    case "loadbalancer":
      return n.algorithm ?? "";
    case "publicip":
      return "1:1 address";
    default:
      return "";
  }
}

export default function Thumb({ topology, layout, labels = false, className, title }: Props) {
  const clip = useId();
  const { nodes, edges } = fromTopology(topology, layout);

  if (nodes.length === 0) {
    return (
      <svg className={`thumb empty ${className ?? ""}`} viewBox="0 0 320 180" role="img" aria-label={title ?? "Empty canvas"}>
        <rect x="96" y="58" width="128" height="64" rx="8" className="thumb-ghost" />
        <path d="M160 78v24M148 90h24" className="thumb-ghost-mark" />
      </svg>
    );
  }

  const box = new Map(
    nodes.map((n) => [n.id, { ...n.position, ...SIZE[n.data.kind], kind: n.data.kind, name: n.data.name, sub: subline(n.data) }]),
  );
  const all = [...box.values()];
  const pad = 48;
  const minX = Math.min(...all.map((b) => b.x)) - pad;
  const minY = Math.min(...all.map((b) => b.y)) - pad;
  const maxX = Math.max(...all.map((b) => b.x + b.w)) + pad;
  const maxY = Math.max(...all.map((b) => b.y + b.h)) + pad;
  // Keep a 16:9 frame so every thumbnail in a list lines up.
  let w = maxX - minX;
  let h = maxY - minY;
  let x0 = minX;
  let y0 = minY;
  if (w / h > 16 / 9) {
    const nh = (w * 9) / 16;
    y0 -= (nh - h) / 2;
    h = nh;
  } else {
    const nw = (h * 16) / 9;
    x0 -= (nw - w) / 2;
    w = nw;
  }

  return (
    <svg
      className={`thumb ${className ?? ""}`}
      viewBox={`${x0} ${y0} ${w} ${h}`}
      role="img"
      aria-label={title ?? `${nodes.length} parts: ${nodes.map((n) => n.data.name).join(", ")}`}
    >
      {edges.map((e) => {
        const a = box.get(e.source);
        const b = box.get(e.target);
        if (!a || !b) return null;
        const sx = a.x + a.w;
        const sy = a.y + a.h / 2;
        const tx = b.x;
        const ty = b.y + b.h / 2;
        const bend = Math.max(40, Math.abs(tx - sx) / 2);
        const cable = (e.className ?? "").split(" ").find((c) => c.startsWith("cable-")) ?? "cable-net";
        return <path key={e.id} className={`thumb-cable ${cable}`} d={`M${sx} ${sy} C${sx + bend} ${sy} ${tx - bend} ${ty} ${tx} ${ty}`} />;
      })}
      {all.map((b, i) => (
        <g key={i} className={`thumb-plate ${b.kind}`}>
          <clipPath id={`${clip}-${i}`}>
            <rect x={b.x} y={b.y} width={b.w} height={b.h} rx="10" />
          </clipPath>
          <rect x={b.x} y={b.y} width={b.w} height={b.h} rx="10" />
          <rect className="thumb-strip" x={b.x} y={b.y} width={b.w} height="10" clipPath={`url(#${clip}-${i})`} />
          {labels && (
            <text x={b.x + 18} y={b.y + 48}>
              {b.kind === "internet" ? "internet" : b.name}
            </text>
          )}
          {labels && b.sub && (
            <text className="thumb-sub" x={b.x + 18} y={b.y + 80}>
              {b.sub}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}
