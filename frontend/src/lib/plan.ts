import type { Action, Plan, TopologyNode } from "../types/topology";

/** Same rule as tf_id() in backend/app/generator.py: node names may hold
 * hyphens, Terraform identifiers may not. */
export function tfId(name: string): string {
  const ident = name.replace(/[^a-zA-Z0-9_]/g, "_");
  return /^[a-zA-Z]/.test(ident) ? ident : `n_${ident}`;
}

/** Strongest action wins when a part has several resources in the plan:
 * a machine whose firewall changes and whose instance is replaced shows as
 * replaced. */
const WEIGHT: Record<Action, number> = { create: 1, update: 2, replace: 3, delete: 4 };

export interface PartPlan {
  action: Action;
  /** Every planned resource that belongs to this part, in plan order. */
  addresses: string[];
}

/** Which drawn part owns a planned resource. Resource names come from the
 * owning node's name (`cloudstack_instance.web`), and resources that join
 * two parts start with the first one (`cloudstack_nic.web_backend`), so the
 * longest node identifier that matches, whole or as a prefix, owns it.
 * Resources no part owns, like the project's SSH key pair, map to null. */
export function ownerOf(address: string, nodes: Pick<TopologyNode, "id" | "name">[]): string | null {
  const ident = address.slice(address.indexOf(".") + 1);
  let best: { id: string; length: number } | null = null;
  for (const n of nodes) {
    const id = tfId(n.name);
    if ((ident === id || ident.startsWith(`${id}_`)) && (!best || id.length > best.length)) {
      best = { id: n.id, length: id.length };
    }
  }
  return best?.id ?? null;
}

export function planByPart(plan: Plan | null | undefined, nodes: Pick<TopologyNode, "id" | "name">[]): Map<string, PartPlan> {
  const out = new Map<string, PartPlan>();
  for (const change of plan?.changes ?? []) {
    const owner = ownerOf(change.address, nodes);
    if (!owner) continue;
    const current = out.get(owner);
    if (!current) {
      out.set(owner, { action: change.action, addresses: [change.address] });
    } else {
      current.addresses.push(change.address);
      if (WEIGHT[change.action] > WEIGHT[current.action]) current.action = change.action;
    }
  }
  return out;
}

export const ACTION_MARK: Record<Action, string> = { create: "+", update: "~", replace: "-/+", delete: "-" };
export const ACTION_WORD: Record<Action, string> = {
  create: "create",
  update: "change",
  replace: "replace",
  delete: "destroy",
};
