import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Job } from "../types/topology";
import PlanView from "./PlanView";

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: "j1",
    project_id: "p1",
    kind: "deploy",
    status: "awaiting_approval",
    requested_by: "alice",
    plan_sha256: "a1b2c3d4e5f60718",
    error: "",
    created_at: "2026-11-15T12:00:00Z",
    finished_at: null,
    plan: {
      counts: { create: 2, update: 0, replace: 0, delete: 0 },
      changes: [
        { address: "cloudstack_network.frontend", action: "create" },
        { address: "cloudstack_instance.web", action: "create" },
      ],
      empty: false,
    },
    ...overrides,
  };
}

describe("plan review", () => {
  it("lists what will change and waits for a decision", async () => {
    const approve = vi.fn();
    const discard = vi.fn();
    render(<PlanView job={job()} busy={false} onApprove={approve} onDiscard={discard} />);
    expect(screen.getByText("+2 create")).toBeInTheDocument();
    expect(screen.getByText("cloudstack_instance.web")).toBeInTheDocument();
    expect(screen.getByText("a1b2c3d4e5")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve and apply" }));
    await userEvent.click(screen.getByRole("button", { name: "Discard plan" }));
    expect(approve).toHaveBeenCalledOnce();
    expect(discard).toHaveBeenCalledOnce();
  });

  it("names the consequence on the button when the plan destroys something", () => {
    const plan = {
      counts: { create: 0, update: 0, replace: 1, delete: 1 },
      changes: [
        { address: "cloudstack_instance.web", action: "replace" as const },
        { address: "cloudstack_instance.db", action: "delete" as const },
      ],
      empty: false,
    };
    render(<PlanView job={job({ plan })} busy={false} onApprove={vi.fn()} onDiscard={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Approve, including the destroys" })).toBeInTheDocument();
    expect(screen.getByText("-2 destroy")).toBeInTheDocument();
  });

  it("offers no buttons once the plan has been decided", () => {
    render(<PlanView job={job({ status: "succeeded" })} busy={false} onApprove={vi.fn()} onDiscard={vi.fn()} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
