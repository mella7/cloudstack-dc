import { describe, expect, it } from "vitest";
import twoTier from "../../../backend/app/templates/two-tier.json";
import type { Topology } from "../types/topology";
import { cableOf, formatPort, fromTopology, nextCidr, nextName, timeLeft, toLayout, toTopology } from "./topology";

const sample = twoTier.topology as Topology;

describe("canvas and contract", () => {
  it("round-trips a topology without changing it", () => {
    const { nodes, edges } = fromTopology(sample, twoTier.layout);
    const back = toTopology(nodes, edges);
    expect(back.nodes).toEqual(sample.nodes);
    expect(back.edges.map((e) => e.id)).toEqual(sample.edges.map((e) => e.id));
  });

  it("keeps node ids stable, so an edit plans a diff and not a rebuild", () => {
    const { nodes } = fromTopology(sample);
    expect(nodes.map((n) => n.id)).toEqual(sample.nodes.map((n) => n.id));
  });

  it("never sends canvas-only state or blank strings to the server", () => {
    const { nodes, edges } = fromTopology(sample);
    nodes[3].data.live = { state: "Running", ip: "10.1.1.11" };
    nodes[3].data.findings = [{ rule: "x", severity: "warn", message: "m", node_id: "web" }];
    nodes[3].data.template = "";
    const web = toTopology(nodes, edges).nodes[3];
    expect(web).not.toHaveProperty("live");
    expect(web).not.toHaveProperty("findings");
    expect(web).not.toHaveProperty("template");
  });

  it("draws every link left to right whatever direction it was stored in", () => {
    const { edges } = fromTopology(sample);
    const kind = (id: string) => sample.nodes.find((n) => n.id === id)!.kind;
    const order = ["internet", "network", "loadbalancer", "vm", "publicip"];
    for (const e of edges) expect(order.indexOf(kind(e.source))).toBeLessThanOrEqual(order.indexOf(kind(e.target)));
  });

  it("uses stored positions and falls back to columns", () => {
    expect(fromTopology(sample, twoTier.layout).nodes[0].position).toEqual(twoTier.layout.inet);
    const auto = fromTopology(sample).nodes;
    expect(auto.find((n) => n.id === "inet")!.position.x).toBeLessThan(auto.find((n) => n.id === "web")!.position.x);
    expect(toLayout(fromTopology(sample, twoTier.layout).nodes)).toEqual(twoTier.layout);
  });
});

describe("cables", () => {
  it("are coloured by what they carry", () => {
    expect(cableOf("network", "internet")).toBe("uplink");
    expect(cableOf("vm", "network")).toBe("net");
    expect(cableOf("loadbalancer", "vm")).toBe("lb");
    expect(cableOf("network", "loadbalancer")).toBe("lb");
    expect(cableOf("publicip", "vm")).toBe("nat");
    expect(fromTopology(sample).edges.map((e) => e.className)).toContain("cable cable-uplink");
  });
});

describe("defaults for new parts", () => {
  it("does not reuse a name or an address range", () => {
    expect(nextName("vm", [])).toBe("vm");
    expect(nextName("vm", ["vm", "vm-2"])).toBe("vm-3");
    expect(nextCidr([])).toBe("10.1.1.0/24");
    expect(nextCidr(["10.1.1.0/24", "10.1.2.0/24"])).toBe("10.1.3.0/24");
  });
});

describe("labels", () => {
  it("formats a port", () => {
    expect(formatPort({ protocol: "tcp", public_port: 8080, private_port: 80, cidr: "0.0.0.0/0" })).toBe("8080→80/tcp");
    expect(formatPort({ protocol: "udp", public_port: 53, private_port: 53, cidr: "0.0.0.0/0" })).toBe("53/udp");
  });

  it("says how long a project has left", () => {
    const now = Date.parse("2026-11-15T12:00:00Z");
    expect(timeLeft("2026-11-18T12:00:00Z", now)).toBe("3 days left");
    expect(timeLeft("2026-11-15T17:30:00Z", now)).toBe("5 h left");
    expect(timeLeft("2026-11-15T12:20:00Z", now)).toBe("20 min left");
    expect(timeLeft("2026-11-15T11:00:00Z", now)).toBe("expired");
    expect(timeLeft(null, now)).toBe("");
  });
});
