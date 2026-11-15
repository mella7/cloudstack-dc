import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { NodeKind } from "../types/topology";
import { canLink } from "./topology";

/** The link table exists in two languages. This reads the Python one and
 * checks the TypeScript one against it for every possible pair, so the two
 * cannot drift apart without a red build. Without it the canvas could draw
 * a cable the server rejects on submit, the worst place to find out. */
describe("link rules match backend/app/schema.py", () => {
  const source = readFileSync(resolve(__dirname, "../../../backend/app/schema.py"), "utf-8");
  const block = source.split("ALLOWED_LINKS")[1].split("}\n")[0];
  const python = [...block.matchAll(/frozenset\(\{"(\w+)",\s*"(\w+)"\}\)/g)].map((m) => [m[1], m[2]] as [NodeKind, NodeKind]);
  const kinds: NodeKind[] = ["vm", "network", "internet", "publicip", "loadbalancer"];

  it("found the Python table", () => {
    expect(python.length).toBeGreaterThanOrEqual(5);
  });

  it("agrees on all 25 pairs", () => {
    const legal = (a: NodeKind, b: NodeKind) => python.some(([x, y]) => (x === a && y === b) || (x === b && y === a));
    const disagreements = kinds.flatMap((a) => kinds.filter((b) => canLink(a, b) !== legal(a, b)).map((b) => `${a}-${b}`));
    expect(disagreements).toEqual([]);
  });

  it("uses the same node kinds as the Python discriminator", () => {
    const declared = [...source.matchAll(/kind: Literal\["(\w+)"\]/g)].map((m) => m[1]).sort();
    expect(declared).toEqual([...kinds].sort());
  });
});
