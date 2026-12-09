import type { components } from "./api-schema";

export type Logo = components["schemas"]["Logo"];
export type LogoStyle = components["schemas"]["LogoStyle"];
export type LogoOverlay = {
  assetId: string;
  x: number;
  y: number;
  width: number;
  opacity: number;
};
export const defaultLogoStyle: LogoStyle = {
  text: "阿拉斯加牛",
  template: "alpine",
  foreground: "#FFFFFF",
  accent: "#67E8F9",
  background: "#123047",
  backgroundEnabled: false,
};
export const logoImage = (id: string) => `/api/v2/logo-images/${id}`;
export function fitLogo(
  overlay: LogoOverlay,
  imageAspect: number,
  videoAspect: number,
) {
  const value = (number: number, fallback: number) =>
    Number.isFinite(number) ? number : fallback;
  const width = Math.max(
    2,
    Math.min(100, value(overlay.width, 22), (100 * imageAspect) / videoAspect),
  );
  const height = (width * videoAspect) / imageAspect;
  return {
    ...overlay,
    width,
    x: Math.max(0, Math.min(100 - width, value(overlay.x, 3))),
    y: Math.max(0, Math.min(100 - height, value(overlay.y, 3))),
    opacity: Math.max(0, Math.min(100, value(overlay.opacity, 85))),
    height,
  };
}

/** Render editable vector shapes and browser CJK typography to a transparent PNG. */
export async function renderLogo(style: LogoStyle): Promise<string> {
  await document.fonts.ready;
  const canvas = document.createElement("canvas");
  canvas.width = 1000;
  canvas.height = 260;
  const ctx = canvas.getContext("2d")!;
  const text = style.text.trim() || "阿拉斯加牛";
  if (style.backgroundEnabled) {
    ctx.fillStyle = style.background;
    ctx.beginPath();
    ctx.roundRect(4, 4, 992, 252, 40);
    ctx.fill();
  }
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.shadowColor = "rgba(0,0,0,.55)";
  ctx.shadowBlur = 5;
  ctx.shadowOffsetY = 2;
  let left = 48,
    available = 904;
  if (style.template === "alpine") {
    // Snow peaks and a broad-horned bull: an original, scalable personal mark.
    ctx.fillStyle = style.accent;
    ctx.beginPath();
    ctx.moveTo(28, 149);
    ctx.lineTo(91, 45);
    ctx.lineTo(128, 104);
    ctx.lineTo(164, 65);
    ctx.lineTo(225, 149);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = style.foreground;
    ctx.beginPath();
    ctx.moveTo(71, 78);
    ctx.lineTo(91, 45);
    ctx.lineTo(112, 79);
    ctx.lineTo(93, 70);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = style.foreground;
    ctx.lineWidth = 10;
    ctx.beginPath();
    ctx.moveTo(65, 140);
    ctx.quadraticCurveTo(42, 130, 40, 111);
    ctx.moveTo(185, 140);
    ctx.quadraticCurveTo(208, 130, 210, 111);
    ctx.stroke();
    ctx.fillStyle = style.foreground;
    ctx.beginPath();
    ctx.moveTo(69, 133);
    ctx.lineTo(95, 144);
    ctx.lineTo(155, 144);
    ctx.lineTo(181, 133);
    ctx.lineTo(164, 169);
    ctx.lineTo(152, 206);
    ctx.quadraticCurveTo(125, 224, 98, 206);
    ctx.lineTo(86, 169);
    ctx.closePath();
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.shadowOffsetY = 0;
    ctx.fillStyle = style.background;
    ctx.beginPath();
    ctx.ellipse(125, 195, 19, 10, 0, 0, Math.PI * 2);
    ctx.fill();
    left = 262;
    available = 698;
  } else if (style.template === "badge") {
    ctx.strokeStyle = style.accent;
    ctx.lineWidth = 7;
    ctx.beginPath();
    ctx.arc(128, 130, 87, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = style.foreground;
    ctx.font = 'bold 108px "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("牛", 128, 133);
    left = 256;
    available = 700;
  }
  ctx.shadowColor = "rgba(0,0,0,.65)";
  ctx.shadowBlur = 5;
  ctx.shadowOffsetY = 2;
  let fontSize = 116;
  const font = () =>
    `bold ${fontSize}px "Microsoft YaHei", "Noto Sans CJK SC", sans-serif`;
  ctx.font = font();
  while (ctx.measureText(text).width > available && fontSize > 24) {
    fontSize--;
    ctx.font = font();
  }
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillStyle = style.foreground;
  ctx.fillText(text, left, 126);
  ctx.shadowBlur = 0;
  ctx.shadowOffsetY = 0;
  ctx.strokeStyle = style.accent;
  ctx.lineWidth = style.template === "minimal" ? 9 : 4;
  ctx.beginPath();
  ctx.moveTo(left + 3, 207);
  ctx.lineTo(Math.min(952, left + ctx.measureText(text).width), 207);
  ctx.stroke();
  return canvas.toDataURL("image/png");
}
