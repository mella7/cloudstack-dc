import type { Action, Job } from "../types/topology";

const SYMBOL: Record<Action, string> = { create: "+", update: "~", replace: "-/+", delete: "-" };
const VERB: Record<Action, string> = { create: "create", update: "change in place", replace: "destroy and recreate", delete: "destroy" };

interface Props {
  job: Job;
  busy: boolean;
  onApprove: () => void;
  onDiscard: () => void;
  /** Pointer over a planned resource, or null when it leaves. The canvas
   * uses it to light up the part that resource belongs to. */
  onHover?: (address: string | null) => void;
}

/** The approval gate. Shows exactly what Terraform planned, plus the static
 * NAT changes the portal will make through the API, and nothing runs until
 * the user says so. The hash is of the saved plan file: apply refuses to run
 * if that file is no longer the one shown here. */
export default function PlanView({ job, busy, onApprove, onDiscard, onHover }: Props) {
  const plan = job.plan;
  if (!plan) return null;
  const waiting = job.status === "awaiting_approval";
  const destructive = plan.counts.delete + plan.counts.replace > 0;

  return (
    <section className="plan" aria-label="Plan">
      <div className="plan-head">
        <span className="add">+{plan.counts.create} create</span>
        <span className="chg">~{plan.counts.update} change</span>
        <span className="del">-{plan.counts.delete + plan.counts.replace} destroy</span>
      </div>
      {plan.empty ? (
        <p className="plan-empty">
          Nothing to change. The cluster already matches the drawing.
        </p>
      ) : (
        <ul onMouseLeave={() => onHover?.(null)}>
          {plan.changes.map((c) => (
            <li key={c.address} className={c.action} title={VERB[c.action]} onMouseEnter={() => onHover?.(c.address)}>
              <span>{SYMBOL[c.action]}</span>
              <span>{c.address}</span>
            </li>
          ))}
        </ul>
      )}
      {waiting && (
        <div className="plan-foot">
          <button className="btn primary" disabled={busy} onClick={onApprove}>
            {destructive ? "Approve, including the destroys" : "Approve and apply"}
          </button>
          <button className="btn" disabled={busy} onClick={onDiscard}>
            Discard plan
          </button>
          <span className="spacer" />
          <span className="plan-hash" title="SHA-256 of the saved plan">
            {job.plan_sha256.slice(0, 10)}
          </span>
        </div>
      )}
    </section>
  );
}
