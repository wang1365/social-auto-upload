<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { media } from "../api";
import { fitLogo, logoImage, type LogoOverlay } from "../logo";

const overlay = defineModel<LogoOverlay>({ required: true });
const aspect = defineModel<number>("aspect", { default: 16 / 9 });
const props = defineProps<{ materialId?: number; imageAspect: number }>();
const stage = ref<HTMLElement>(),
  canvas = ref<HTMLElement>(),
  video = ref<HTMLVideoElement>();
const size = ref({ width: 0, height: 0 }),
  failed = ref(false);
const fitted = computed(() =>
  fitLogo(overlay.value, props.imageAspect, aspect.value),
);
const canvasStyle = computed(() => {
  const width = Math.min(size.value.width, size.value.height * aspect.value);
  return { width: `${width}px`, height: `${width / aspect.value}px` };
});
const boxStyle = computed(() => ({
  left: `${fitted.value.x}%`,
  top: `${fitted.value.y}%`,
  width: `${fitted.value.width}%`,
  height: `${fitted.value.height}%`,
}));
let observer: ResizeObserver | undefined;
let gesture: {
  mode: "move" | "resize";
  x: number;
  y: number;
  original: LogoOverlay;
  bounds: DOMRect;
} | null = null;
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    size.value = {
      width: entry.contentRect.width,
      height: entry.contentRect.height,
    };
  });
  if (stage.value) observer.observe(stage.value);
});
onUnmounted(() => observer?.disconnect());
watch(
  () => props.materialId,
  () => {
    failed.value = false;
    gesture = null;
  },
);
function loaded() {
  if (video.value)
    aspect.value = video.value.videoWidth / video.value.videoHeight || 16 / 9;
}
function begin(event: PointerEvent, mode: "move" | "resize") {
  if (event.button !== 0 || !canvas.value) return;
  event.preventDefault();
  event.stopPropagation();
  video.value?.pause();
  const target = event.currentTarget as HTMLElement;
  target.focus();
  target.setPointerCapture(event.pointerId);
  gesture = {
    mode,
    x: event.clientX,
    y: event.clientY,
    original: { ...fitted.value },
    bounds: canvas.value.getBoundingClientRect(),
  };
}
function move(event: PointerEvent) {
  if (!gesture) return;
  const dx = ((event.clientX - gesture.x) / gesture.bounds.width) * 100;
  const dy = ((event.clientY - gesture.y) / gesture.bounds.height) * 100;
  const next = { ...gesture.original };
  if (gesture.mode === "move") {
    next.x += dx;
    next.y += dy;
  } else {
    const delta =
      Math.abs(dx) >= Math.abs((dy * props.imageAspect) / aspect.value)
        ? dx
        : (dy * props.imageAspect) / aspect.value;
    next.width = Math.max(
      2,
      Math.min(
        next.width + delta,
        100 - next.x,
        ((100 - next.y) * props.imageAspect) / aspect.value,
      ),
    );
  }
  const fit = fitLogo(next, props.imageAspect, aspect.value);
  overlay.value = {
    assetId: fit.assetId,
    x: fit.x,
    y: fit.y,
    width: fit.width,
    opacity: fit.opacity,
  };
}
function keyboard(event: KeyboardEvent) {
  if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key))
    return;
  event.preventDefault();
  const step = event.shiftKey ? 0.1 : 1;
  const next = { ...overlay.value };
  if (event.key === "ArrowLeft") next.x -= step;
  if (event.key === "ArrowRight") next.x += step;
  if (event.key === "ArrowUp") next.y -= step;
  if (event.key === "ArrowDown") next.y += step;
  const fit = fitLogo(next, props.imageAspect, aspect.value);
  overlay.value = {
    assetId: fit.assetId,
    x: fit.x,
    y: fit.y,
    width: fit.width,
    opacity: fit.opacity,
  };
}
</script>

<template>
  <div ref="stage" class="logo-stage">
    <div ref="canvas" class="logo-canvas" :style="canvasStyle">
      <video
        v-if="materialId && !failed"
        ref="video"
        :key="materialId"
        :src="media(materialId)"
        preload="auto"
        controls
        playsinline
        @loadedmetadata="loaded"
        @error="failed = true"
      />
      <div v-else class="logo-video-placeholder">
        {{
          failed
            ? "视频无法播放，仍可调整水印位置"
            : "画面示意 · 下载后可生成成片预览"
        }}
      </div>
      <div
        class="logo-transform"
        :style="boxStyle"
        role="button"
        tabindex="0"
        aria-label="拖拽 Logo 调整位置，方向键微调"
        @pointerdown="begin($event, 'move')"
        @pointermove="move"
        @pointerup="gesture = null"
        @pointercancel="gesture = null"
        @lostpointercapture="gesture = null"
        @keydown="keyboard"
      >
        <img
          :src="logoImage(overlay.assetId)"
          alt="视频 Logo 水印"
          draggable="false"
          :style="{ opacity: overlay.opacity / 100 }"
        />
        <span class="logo-transform-label">拖拽移动</span>
        <button
          class="logo-resize"
          aria-label="拖拽缩放 Logo"
          @pointerdown.stop="begin($event, 'resize')"
          @pointermove.stop="move"
          @pointerup.stop="gesture = null"
          @pointercancel.stop="gesture = null"
          @lostpointercapture.stop="gesture = null"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.logo-stage {
  width: 100%;
  height: 100%;
  min-height: 220px;
  display: grid;
  place-items: center;
  overflow: hidden;
}
.logo-canvas {
  position: relative;
  background: #192838;
  flex-shrink: 0;
}
.logo-canvas video {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
}
.logo-video-placeholder {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  padding: 16px;
  text-align: center;
  color: #91a5bc;
  font-size: 13px;
  background-image: linear-gradient(135deg, #163e51, #172034);
}
.logo-transform {
  position: absolute;
  cursor: move;
  border: 1px solid #72dffa;
  outline-offset: 3px;
  touch-action: none;
  user-select: none;
}
.logo-transform img {
  width: 100%;
  height: 100%;
  display: block;
  pointer-events: none;
}
.logo-transform-label {
  position: absolute;
  left: -1px;
  top: -22px;
  height: 21px;
  background: #146478;
  color: #fff;
  padding: 2px 6px;
  font-size: 11px;
  white-space: nowrap;
  pointer-events: none;
}
.logo-resize {
  position: absolute;
  width: 16px;
  height: 16px;
  right: -8px;
  bottom: -8px;
  border: 2px solid #fff;
  border-radius: 3px;
  background: #2386a0;
  cursor: nwse-resize;
  touch-action: none;
  padding: 0;
}
</style>
