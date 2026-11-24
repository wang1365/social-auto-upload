export interface WatermarkRegion {
  x: number;
  y: number;
  width: number;
  height: number;
}

export function cornerRegion(corner = "top-right"): WatermarkRegion {
  return {
    x: corner.endsWith("right") ? 75 : 5,
    y: corner.startsWith("bottom") ? 85 : 5,
    width: 20,
    height: 10,
  };
}

export function drawnRegion(
  start: { x: number; y: number },
  end: { x: number; y: number },
): WatermarkRegion | null {
  const clamp = (value: number) => Math.max(0, Math.min(100, value));
  const x = Math.min(clamp(start.x), clamp(end.x));
  const y = Math.min(clamp(start.y), clamp(end.y));
  const width = Math.abs(clamp(end.x) - clamp(start.x));
  const height = Math.abs(clamp(end.y) - clamp(start.y));
  if (width < 0.5 || height < 0.5) return null;
  return { x, y, width, height };
}
