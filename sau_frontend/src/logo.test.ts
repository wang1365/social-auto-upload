import { describe, expect, it } from "vitest";
import { fitLogo } from "./logo";

describe("Logo placement in different video shapes", () => {
  const overlay = {
    assetId: "a".repeat(32),
    width: 40,
    x: 90,
    y: 95,
    opacity: 60,
  };
  it("fits the bottom right of a portrait video while preserving image proportions", () => {
    const result = fitLogo(overlay, 4, 9 / 16);
    expect(result.x + result.width).toBe(100);
    expect(result.y + result.height).toBe(100);
    expect((result.width / result.height) * (9 / 16)).toBe(4);
    expect(result.opacity).toBe(60);
  });
  it("keeps a tall Logo inside a landscape video", () => {
    const result = fitLogo({ ...overlay, width: 100 }, 1 / 3, 16 / 9);
    expect(result.height).toBeCloseTo(100);
    expect(result.width).toBeCloseTo(18.75);
    expect(result.x + result.width).toBeLessThanOrEqual(100);
  });
  it("recovers when a numeric placement field is cleared", () => {
    const result = fitLogo(
      { ...overlay, x: undefined!, y: NaN, width: undefined! },
      4,
      16 / 9,
    );
    expect(result.x).toBe(3);
    expect(result.y).toBe(3);
    expect(result.width).toBe(22);
  });
});
