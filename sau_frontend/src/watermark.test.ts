import { describe, expect, it } from "vitest";
import { cornerRegion, drawnRegion } from "./watermark";

describe("watermark region selection", () => {
  it("maps a reverse drag to a bounded region on the original picture", () => {
    expect(drawnRegion({ x: 110, y: 40 }, { x: 70, y: -5 })).toEqual({
      x: 70,
      y: 0,
      width: 30,
      height: 40,
    });
  });
  it("ignores clicks and tiny accidental selections", () => {
    expect(drawnRegion({ x: 10, y: 10 }, { x: 10.1, y: 20 })).toBeNull();
  });
  it("creates independent editable presets for all four corners", () => {
    expect(cornerRegion("bottom-left")).toEqual({
      x: 5,
      y: 85,
      width: 20,
      height: 10,
    });
    const region = cornerRegion();
    region.x = 0;
    expect(cornerRegion().x).toBe(75);
  });
});
