import { describe, expect, it } from "vitest";
import { ownerOf, planByPart, tfId } from "./plan";

const nodes = [
  { id: "n1", name: "web" },
  { id: "n2", name: "web-2" },
  { id: "n3", name: "backend" },
  { id: "n4", name: "db" },
];

describe("plan to parts", () => {
  it("mirrors tf_id from the generator", () => {
    expect(tfId("web-2")).toBe("web_2");
    expect(tfId("2nd")).toBe("n_2nd");
  });

  it("gives a resource to the part it is named after", () => {
    expect(ownerOf("cloudstack_instance.web", nodes)).toBe("n1");
    expect(ownerOf("cloudstack_firewall.web_2", nodes)).toBe("n2");
    expect(ownerOf("cloudstack_disk.db_data", nodes)).toBe("n4");
  });

  it("gives a joining resource to the longest matching name", () => {
    expect(ownerOf("cloudstack_nic.web_2_backend", nodes)).toBe("n2");
    expect(ownerOf("cloudstack_nic.web_backend", nodes)).toBe("n1");
  });

  it("leaves project-wide resources unowned", () => {
    expect(ownerOf("cloudstack_ssh_keypair.owner", nodes)).toBeNull();
  });

  it("keeps the strongest action per part", () => {
    const parts = planByPart(
      {
        empty: false,
        counts: { create: 1, update: 1, replace: 1, delete: 0 },
        changes: [
          { address: "cloudstack_firewall.web", action: "update" },
          { address: "cloudstack_instance.web", action: "replace" },
          { address: "cloudstack_disk.db_data", action: "create" },
        ],
      },
      nodes,
    );
    expect(parts.get("n1")).toEqual({ action: "replace", addresses: ["cloudstack_firewall.web", "cloudstack_instance.web"] });
    expect(parts.get("n4")?.action).toBe("create");
    expect(parts.has("n3")).toBe(false);
  });
});
