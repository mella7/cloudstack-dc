import { Globe, MapPin, Network, Server, Split, type LucideIcon, type LucideProps } from "lucide-react";
import type { NodeKind } from "../types/topology";

/** One icon set, one size, one stroke. Icons are decoration next to a word,
 * so they are hidden from screen readers; the word carries the meaning. */
export const ICON: LucideProps = { size: 16, strokeWidth: 1.5, "aria-hidden": true };

export const KIND_ICON: Record<NodeKind, LucideIcon> = {
  network: Network,
  vm: Server,
  internet: Globe,
  loadbalancer: Split,
  publicip: MapPin,
};

export const KIND_NAME: Record<NodeKind, string> = {
  network: "Network",
  vm: "Machine",
  internet: "Internet",
  loadbalancer: "Balancer",
  publicip: "Public address",
};

export function KindIcon({ kind }: { kind: NodeKind }) {
  const Icon = KIND_ICON[kind];
  return <Icon {...ICON} />;
}
