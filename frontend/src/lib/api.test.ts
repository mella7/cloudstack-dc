import { describe, expect, it } from "vitest";
import { parseError, parseSse } from "./api";

describe("event stream parsing", () => {
  it("reads complete events and keeps the unfinished tail", () => {
    const { events, rest } = parseSse("id: 1\nevent: log\ndata: first\n\nid: 2\nevent: log\ndata: sec");
    expect(events).toEqual([{ event: "log", id: "1", data: "first" }]);
    expect(rest).toBe("id: 2\nevent: log\ndata: sec");
  });

  it("handles a line split across two network chunks", () => {
    const a = parseSse("id: 7\nevent: log\ndata: cloudstack_inst");
    expect(a.events).toEqual([]);
    const b = parseSse(a.rest + "ance.web: Creating...\n\n");
    expect(b.events).toEqual([{ event: "log", id: "7", data: "cloudstack_instance.web: Creating..." }]);
  });

  it("accepts CRLF, events without ids, and ignores keep-alive comments", () => {
    const { events } = parseSse(": ping\r\n\r\nevent: status\r\ndata: applying\r\n\r\nevent: end\r\ndata: succeeded\r\n\r\n");
    expect(events).toEqual([
      { event: "status", id: null, data: "applying" },
      { event: "end", id: null, data: "succeeded" },
    ]);
  });

  it("preserves leading indentation in a log line", () => {
    expect(parseSse("event: log\ndata:   + cloudstack_network.frontend\n\n").events[0].data).toBe("  + cloudstack_network.frontend");
  });
});

describe("error messages", () => {
  it("turns both server error shapes into one sentence", () => {
    expect(parseError(409, '{"detail":"this project already has a run in progress"}').message).toBe(
      "this project already has a run in progress",
    );
    const policy = parseError(422, '{"detail":{"message":"web opens port 22","findings":[{"rule":"r","severity":"deny","message":"m","node_id":"web"}]}}');
    expect(policy.message).toBe("web opens port 22");
    expect(policy.findings[0].node_id).toBe("web");
    expect(parseError(502, "Bad Gateway").message).toBe("Bad Gateway");
  });
});
