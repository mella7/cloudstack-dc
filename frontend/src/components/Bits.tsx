import { useEffect, type ReactNode } from "react";
import type { Counts, JobStatus, ProjectStatus } from "../types/topology";

const LAMP: Record<string, string> = {
  running: "ok",
  succeeded: "ok",
  failed: "bad",
  planning: "busy",
  applying: "busy",
  destroying: "busy",
  queued: "busy",
  approved: "busy",
  reconciling: "busy",
  // Waiting on a person, not on the cluster: steady, not blinking.
  awaiting_approval: "wait",
  cancelled: "",
};

const WORDS: Record<string, string> = {
  draft: "Not deployed",
  planning: "Planning",
  awaiting_approval: "Waiting for your approval",
  applying: "Applying",
  running: "Running",
  failed: "Failed",
  destroying: "Destroying",
  destroyed: "Destroyed",
};

export function Lamp({ status }: { status: ProjectStatus | JobStatus | string }) {
  return <span className={`lamp ${LAMP[status] ?? ""}`} role="img" aria-label={WORDS[status] ?? status} />;
}

export const statusWords = (status: string) => WORDS[status] ?? status;

const LABELS: Array<[keyof Counts, string]> = [
  ["machines", "Machines"],
  ["networks", "Networks"],
  ["public_ips", "Addresses"],
];

/** Quota as a row of segments, like the LED bar on a switch. `held` is what
 * the user has now, `total` is what they would have after this change, and
 * the difference is drawn brighter so the cost of the change is visible. */
export function Meters({
  held,
  total,
  quota,
}: {
  held: Partial<Counts>;
  total?: Partial<Counts>;
  quota: Partial<Counts>;
}) {
  return (
    <div className="meters" aria-label="Quota">
      {LABELS.filter(([key]) => quota[key] !== undefined).map(([key, label]) => {
        const cap = quota[key] ?? 0;
        const now = held[key] ?? 0;
        const after = total?.[key] ?? now;
        const segments = Math.min(cap, 12);
        const scale = cap / segments;
        return (
          <div key={key} className={`meter${after > cap ? " over" : ""}`} title={`${label}: ${after} of ${cap}`}>
            <span className="meter-label">{label}</span>
            <span className="bar">
              {Array.from({ length: segments }, (_, i) => {
                const level = (i + 1) * scale;
                return <i key={i} className={`seg${level <= now ? " on" : level <= after ? " add" : ""}`} />;
              })}
              <span className="count">
                {after}/{cap}
              </span>
            </span>
          </div>
        );
      })}
    </div>
  );
}

export function Dialog({
  title,
  lead,
  wide,
  onClose,
  children,
}: {
  title: string;
  lead?: string;
  wide?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`dialog${wide ? " wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <h2>{title}</h2>
        {lead && <p className="lead">{lead}</p>}
        {children}
      </div>
    </div>
  );
}
