import { describe as group, expect, it } from "vitest";
import { byDay, dayLabel, describe, detailText } from "./words";

const now = new Date(2026, 11, 12, 15, 0);

group("activity wording", () => {
  it("says what happened in words", () => {
    expect(describe({ id: 1, at: "", actor: "alice", action: "machine.stop", project_id: "p", detail: { machine: "web" } })).toBe(
      "stopped a machine: web",
    );
    expect(describe({ id: 2, at: "", actor: "alice", action: "something.new", project_id: null, detail: {} })).toBe("something new");
  });

  it("keeps detail short and drops the job id", () => {
    expect(detailText({ id: 1, at: "", actor: "a", action: "plan.approved", project_id: "p", detail: { job: "j1", sha256: "a8396b231589" } })).toBe(
      "plan a8396b2315",
    );
  });

  it("reads cloud events without ids or raw states", () => {
    const event = {
      id: 3,
      at: "",
      actor: "carol",
      action: "cloud.connected",
      project_id: null,
      detail: { cloud: "aws-prod", provider: "aws", state: "next_release" },
    };
    expect(describe(event)).toBe("connected a cloud");
    expect(detailText(event)).toBe("on aws-prod, AWS, adapter in the next release");
  });

  it("labels days relative to today", () => {
    expect(dayLabel(new Date(2026, 11, 12, 9).toISOString(), now)).toBe("Today");
    expect(dayLabel(new Date(2026, 11, 11, 23).toISOString(), now)).toBe("Yesterday");
  });

  it("groups consecutive events by day", () => {
    const at = (d: number) => new Date(2026, 11, d, 10).toISOString();
    expect(byDay([{ at: at(12) }, { at: at(12) }, { at: at(10) }], now).map((g) => g.items.length)).toEqual([2, 1]);
  });
});
