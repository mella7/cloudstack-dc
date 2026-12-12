import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { Provider } from "../types/topology";
import { ConnectDialog } from "./Clouds";

const PROVIDERS: Provider[] = [
  {
    id: "cloudstack",
    label: "Apache CloudStack",
    summary: "Machines and networks.",
    deploys: true,
    region_label: "Zone",
    fields: [
      { key: "endpoint", label: "API URL", kind: "endpoint", required: true, placeholder: "", help: "" },
      { key: "region", label: "Zone", kind: "region", required: true, placeholder: "", help: "" },
      { key: "api_key", label: "Admin API key", kind: "secret", required: true, placeholder: "", help: "" },
      { key: "template", label: "Default template", kind: "setting", required: false, placeholder: "", help: "" },
    ],
  },
  {
    id: "aws",
    label: "Amazon Web Services",
    summary: "EC2 in one region.",
    deploys: false,
    region_label: "Region",
    fields: [
      { key: "region", label: "Region", kind: "region", required: true, placeholder: "", help: "" },
      { key: "secret_access_key", label: "Secret access key", kind: "secret", required: true, placeholder: "", help: "" },
    ],
  },
];

describe("connect a cloud", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows the chosen provider's own fields, with secrets hidden", async () => {
    render(<ConnectDialog providers={PROVIDERS} taken={[]} onClose={() => {}} onSaved={() => {}} />);
    expect(screen.getByLabelText("API URL")).toBeInTheDocument();
    expect(screen.getByLabelText("Admin API key")).toHaveAttribute("type", "password");

    await userEvent.click(screen.getByLabelText(/Amazon Web Services/));
    expect(screen.queryByLabelText("API URL")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Secret access key")).toHaveAttribute("type", "password");
  });

  it("only tests and saves once the required fields are filled", async () => {
    const test = vi.spyOn(api, "testCloud").mockResolvedValue({
      ok: null,
      state: "next_release",
      message: "The Amazon Web Services adapter ships in the next release. The connection can be saved now.",
      zones: [],
    });
    render(<ConnectDialog providers={PROVIDERS} taken={["taken"]} onClose={() => {}} onSaved={() => {}} />);
    await userEvent.click(screen.getByLabelText(/Amazon Web Services/));
    const testButton = screen.getByRole("button", { name: "Test connection" });
    expect(testButton).toBeDisabled();

    await userEvent.type(screen.getByLabelText("Region"), "eu-central-1");
    await userEvent.type(screen.getByLabelText("Secret access key"), "s3cr3t");
    await userEvent.click(testButton);
    expect(test).toHaveBeenCalledWith("aws", { region: "eu-central-1", secret_access_key: "s3cr3t" });
    expect(screen.getByRole("status")).toHaveTextContent("adapter ships in the next release");

    // Save also needs a name nobody else uses.
    const save = screen.getByRole("button", { name: "Save connection" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name in the portal"), "taken");
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name in the portal"), "-2");
    expect(save).toBeEnabled();
  });
});
