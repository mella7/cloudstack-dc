import type { AuditEvent } from "../types/topology";

/** One wording for the audit trail, used by the project's activity tab and
 * the activity page, so the same event never reads two ways. */
export const ACTION_WORDS: Record<string, string> = {
  "auth.login": "signed in",
  "project.created": "created the project",
  "project.edited": "changed the topology",
  "project.retried": "retried the run",
  "project.destroy_requested": "asked to destroy it",
  "project.extended": "extended its lifetime",
  "project.expired": "lifetime ran out",
  "plan.approved": "approved the plan",
  "plan.cancelled": "discarded the plan",
  "deploy.succeeded": "apply finished",
  "deploy.failed": "run failed",
  "destroy.succeeded": "destroy finished",
  "destroy.failed": "destroy failed",
  "machine.start": "started a machine",
  "machine.stop": "stopped a machine",
  "machine.reboot": "rebooted a machine",
  "machine.console": "opened a console",
  "policy.denied": "was blocked by policy",
  "profile.ssh_key": "updated their SSH key",
  "identity.provisioned": "created a cloud account",
  "cloud.connected": "connected a cloud",
  "cloud.checked": "checked a cloud connection",
  "cloud.removed": "removed a cloud",
};

const PROVIDER_NAMES: Record<string, string> = {
  cloudstack: "CloudStack",
  openstack: "OpenStack",
  proxmox: "Proxmox VE",
  aws: "AWS",
};

const CHECK_WORDS: Record<string, string> = {
  connected: "connection works",
  failed: "connection failed",
  next_release: "adapter in the next release",
};

export function describe(event: AuditEvent): string {
  const words = ACTION_WORDS[event.action] ?? event.action.replace(/[._]/g, " ");
  return typeof event.detail.machine === "string" ? `${words}: ${event.detail.machine}` : words;
}

/** Families for the filter on the activity page. */
export const FAMILIES: Array<{ id: string; label: string; match: (action: string) => boolean }> = [
  { id: "all", label: "Everything", match: () => true },
  { id: "runs", label: "Plans and runs", match: (a) => /^(plan|deploy|destroy|project)\./.test(a) },
  { id: "machines", label: "Machines", match: (a) => a.startsWith("machine.") },
  { id: "policy", label: "Policy", match: (a) => a.startsWith("policy.") },
  { id: "clouds", label: "Clouds", match: (a) => a.startsWith("cloud.") },
  { id: "auth", label: "Sign-ins", match: (a) => /^(auth|profile|identity)\./.test(a) },
];

/** Leftover detail worth showing, as short readable pairs. The job id and
 * values already said in words are dropped. */
export function detailText(event: AuditEvent): string {
  return Object.entries(event.detail)
    .filter(([k]) => !["job", "machine", "set", "name"].includes(k))
    .map(([k, v]) => {
      const value = Array.isArray(v) ? v.join(", ") : String(v);
      if (k === "sha256") return `plan ${value.slice(0, 10)}`;
      if (k === "cloud") return `on ${value}`;
      if (k === "provider") return PROVIDER_NAMES[value] ?? value;
      if (k === "state") return CHECK_WORDS[value] ?? value;
      if (k === "accounts") return `${value} user ${value === "1" ? "account" : "accounts"} forgotten`;
      if (k === "public_ips") return `${value} ${value === "1" ? "address" : "addresses"}`;
      if (k === "disk_gb") return `${value} GB disk`;
      if (["machines", "networks"].includes(k)) return `${value} ${value === "1" ? k.slice(0, -1) : k}`;
      return `${k.replace(/_/g, " ")} ${value}`;
    })
    .join(", ");
}

export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** "Today", "Yesterday", then "Fri 11 Dec". */
export function dayLabel(iso: string, now = new Date()): string {
  const day = new Date(iso);
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diff = Math.round((start(now) - start(day)) / 86_400_000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return day.toLocaleDateString([], {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(day.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}),
  });
}

export function byDay<T extends { at: string }>(items: T[], now = new Date()): Array<{ label: string; items: T[] }> {
  const groups: Array<{ label: string; items: T[] }> = [];
  for (const item of items) {
    const label = dayLabel(item.at, now);
    const last = groups[groups.length - 1];
    if (last?.label === label) last.items.push(item);
    else groups.push({ label, items: [item] });
  }
  return groups;
}
