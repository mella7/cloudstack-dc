import type { Edge, Node } from "reactflow";
import type { Action, Finding, Layout, NodeKind, PortRule, Topology, TopologyNode } from "../types/topology";

/** Same table as ALLOWED_LINKS in backend/app/schema.py. A test reads the
 * Python file and fails if the two ever disagree. */
const LEGAL: Array<[NodeKind, NodeKind]> = [
  ["vm", "network"],
  ["network", "internet"],
  ["vm", "loadbalancer"],
  ["network", "loadbalancer"],
  ["vm", "publicip"],
];

export function canLink(a: NodeKind, b: NodeKind): boolean {
  return LEGAL.some(([x, y]) => (x === a && y === b) || (x === b && y === a));
}

/** Cables are coloured by what they carry, the way patch leads are in a
 * real rack, so a topology can be read from across the room. */
export type Cable = "uplink" | "net" | "lb" | "nat";

export function cableOf(a: NodeKind, b: NodeKind): Cable {
  const kinds = new Set([a, b]);
  if (kinds.has("internet")) return "uplink";
  if (kinds.has("loadbalancer")) return "lb";
  if (kinds.has("publicip")) return "nat";
  return "net";
}

/** Left-to-right order on the canvas. Links are undirected in the contract,
 * so they are always drawn from the lower rank to the higher one. */
export const RANK: Record<NodeKind, number> = { internet: 0, network: 1, loadbalancer: 2, vm: 3, publicip: 4 };

export const DEFAULTS: Record<NodeKind, Omit<TopologyNode, "id" | "kind">> = {
  vm: { name: "vm", ports: [], init: "none" },
  network: { name: "network", cidr: "10.1.1.0/24" },
  internet: { name: "internet" },
  publicip: { name: "public-ip" },
  loadbalancer: { name: "lb", algorithm: "roundrobin", public_port: 80, private_port: 80 },
};

export function nextName(kind: NodeKind, taken: string[]): string {
  const stem = DEFAULTS[kind].name;
  if (!taken.includes(stem)) return stem;
  for (let i = 2; i < 200; i += 1) {
    if (!taken.includes(`${stem}-${i}`)) return `${stem}-${i}`;
  }
  return `${stem}-${Date.now()}`;
}

/** A new network should not collide with the ones already drawn. */
export function nextCidr(taken: string[]): string {
  for (let i = 1; i < 250; i += 1) {
    const candidate = `10.1.${i}.0/24`;
    if (!taken.includes(candidate)) return candidate;
  }
  return "10.1.1.0/24";
}

export interface Live {
  state?: string;
  ip?: string;
  address?: string;
}

export type PlateData = TopologyNode & {
  live?: Live;
  findings?: Finding[];
  readOnly?: boolean;
  /** What the plan under review does to this part, if anything. */
  plan?: Action;
  /** The plan line under the pointer belongs to this part. */
  planFocus?: boolean;
};
export type CanvasNode = Node<PlateData>;

export function orient(a: TopologyNode, b: TopologyNode): [TopologyNode, TopologyNode] {
  return RANK[a.kind] <= RANK[b.kind] ? [a, b] : [b, a];
}

export function toEdge(id: string, a: TopologyNode, b: TopologyNode): Edge {
  const [source, target] = orient(a, b);
  return {
    id,
    source: source.id,
    target: target.id,
    type: "default",
    className: `cable cable-${cableOf(a.kind, b.kind)}`,
  };
}

export function fromTopology(topology: Topology, layout: Layout = {}): { nodes: CanvasNode[]; edges: Edge[] } {
  const rows: Partial<Record<NodeKind, number>> = {};
  const nodes: CanvasNode[] = topology.nodes.map((n) => {
    const row = rows[n.kind] ?? 0;
    rows[n.kind] = row + 1;
    return {
      id: n.id,
      type: n.kind,
      position: layout[n.id] ?? { x: RANK[n.kind] * 270, y: row * 190 + (n.kind === "loadbalancer" ? 120 : 0) },
      data: { ...n },
    };
  });
  const byId = new Map(topology.nodes.map((n) => [n.id, n]));
  const edges = topology.edges.flatMap((e) => {
    const a = byId.get(e.source);
    const b = byId.get(e.target);
    return a && b ? [toEdge(e.id, a, b)] : [];
  });
  return { nodes, edges };
}

export function toTopology(nodes: CanvasNode[], edges: Edge[]): Topology {
  return {
    nodes: nodes.map((n) => clean({ ...n.data, id: n.id })),
    edges: edges.map((e) => ({ id: e.id, source: e.source, target: e.target })),
  };
}

export function toLayout(nodes: CanvasNode[]): Layout {
  return Object.fromEntries(nodes.map((n) => [n.id, { x: Math.round(n.position.x), y: Math.round(n.position.y) }]));
}

/** Drop canvas-only fields and blank strings, so the backend sees an
 * absent value rather than an empty one. */
function clean(data: PlateData): TopologyNode {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(data)) {
    if (["live", "findings", "readOnly", "plan", "planFocus"].includes(key)) continue;
    if (value === undefined || value === "" || value === null) continue;
    out[key] = value;
  }
  return out as unknown as TopologyNode;
}

export function formatPort(p: PortRule): string {
  return p.public_port === p.private_port ? `${p.public_port}/${p.protocol}` : `${p.public_port}→${p.private_port}/${p.protocol}`;
}

export function timeLeft(expiresAt: string | null, now = Date.now()): string {
  if (!expiresAt) return "";
  const ms = new Date(expiresAt).getTime() - now;
  if (ms <= 0) return "expired";
  const hours = Math.floor(ms / 3_600_000);
  if (hours >= 48) return `${Math.floor(hours / 24)} days left`;
  if (hours >= 1) return `${hours} h left`;
  return `${Math.max(1, Math.floor(ms / 60_000))} min left`;
}
