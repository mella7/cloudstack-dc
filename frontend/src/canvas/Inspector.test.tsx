import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { TopologyNode } from "../types/topology";
import Inspector from "./Inspector";

const vm: TopologyNode = { id: "v1", kind: "vm", name: "web", ports: [] };
const open = { protocol: "tcp" as const, public_port: 8080, private_port: 80, cidr: "0.0.0.0/0" };

function show(node: TopologyNode | null, onChange = vi.fn(), findings = []) {
  render(<Inspector node={node} findings={findings} catalog={null} onChange={onChange} onRemove={vi.fn()} />);
  return onChange;
}

describe("inspector", () => {
  it("explains itself when nothing is selected", () => {
    show(null);
    expect(screen.getByText(/select a part/i)).toBeInTheDocument();
  });

  it("opens a port with the numbers and source range that were typed", async () => {
    const onChange = show(vm);
    await userEvent.clear(screen.getByLabelText("Outside"));
    await userEvent.type(screen.getByLabelText("Outside"), "2222");
    await userEvent.clear(screen.getByLabelText("Machine"));
    await userEvent.type(screen.getByLabelText("Machine"), "22");
    await userEvent.clear(screen.getByLabelText("Allowed from"));
    await userEvent.type(screen.getByLabelText("Allowed from"), "10.0.0.0/8");
    await userEvent.click(screen.getByRole("button", { name: "Open port" }));
    expect(onChange).toHaveBeenCalledWith({ ports: [{ protocol: "tcp", public_port: 2222, private_port: 22, cidr: "10.0.0.0/8" }] });
  });

  it("will not open the same outside port twice", () => {
    show({ ...vm, ports: [open] });
    expect(screen.getByRole("button", { name: "Open port" })).toBeDisabled();
  });

  it("closes a port", async () => {
    const onChange = show({ ...vm, ports: [open] });
    await userEvent.click(screen.getByLabelText("Close port 8080"));
    expect(onChange).toHaveBeenCalledWith({ ports: [] });
  });

  it("shows the policy findings for the selected part", () => {
    render(
      <Inspector
        node={vm}
        findings={[{ rule: "exposure.admin_ports_open_to_world", severity: "deny", message: "web opens port 22 to 0.0.0.0/0", node_id: "v1" }]}
        catalog={null}
        onChange={vi.fn()}
        onRemove={vi.fn()}
      />,
    );
    expect(screen.getByText("web opens port 22 to 0.0.0.0/0")).toBeInTheDocument();
  });

  it("has no name field for the internet node", () => {
    show({ id: "i", kind: "internet", name: "internet" });
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
  });
});
