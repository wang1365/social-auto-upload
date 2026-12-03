import { describe, expect, it } from "vitest";
import { restoreFlow } from "./publish-flow";

describe("staged publishing draft", () => {
  it("recovers download and processing identities across navigation", () => {
    const flow = {
      step: 2,
      inputs: [{ material_id: 12, title: "文案", description: "", tags: [] }],
      jobs: [{ materialId: 12, taskId: "processing-task" }],
      download: null,
      visual: true,
      audio: null,
    };
    expect(restoreFlow(JSON.stringify(flow))).toEqual(flow);
    expect(
      restoreFlow(
        JSON.stringify({
          ...flow,
          step: 1,
          download: {
            id: "download-task",
            title: "标题",
            tags: [],
            description: "",
          },
        }),
      ).download?.id,
    ).toBe("download-task");
  });
  it("discards malformed cached stages", () => {
    for (const raw of [
      "broken",
      "null",
      '{"step":4}',
      JSON.stringify({ step: 3, inputs: [{ material_id: -1 }], jobs: [] }),
    ])
      expect(restoreFlow(raw).step).toBe(1);
  });
});
