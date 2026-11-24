<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { media } from "../api";
import { drawnRegion, type WatermarkRegion } from "../watermark";

const props = defineProps<{
  materialId?: number;
  regions: WatermarkRegion[];
  drawing?: boolean;
  expanded?: boolean;
  initialTime?: number;
}>();
const aspect = defineModel<number>("aspect", { default: 16 / 9 });
const emit = defineEmits<{ add: [region: WatermarkRegion] }>();
const stage = ref<HTMLElement>();
const video = ref<HTMLVideoElement>();
const videoError = ref(false);
const size = ref({ width: 0, height: 0 });
const start = ref<{ x: number; y: number } | null>(null);
const end = ref<{ x: number; y: number } | null>(null);
const draft = computed(() =>
  start.value && end.value ? drawnRegion(start.value, end.value) : null,
);
const canvasStyle = computed(() => {
  const height = props.expanded ? size.value.height : 320;
  const width = Math.min(size.value.width, height * aspect.value);
  return { width: `${width}px`, height: `${width / aspect.value}px` };
});
let observer: ResizeObserver | undefined;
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
  () => props.drawing,
  () => {
    start.value = end.value = null;
  },
);
watch(
  () => props.materialId,
  () => {
    videoError.value = false;
  },
);
function pause() {
  video.value?.pause();
  return video.value?.currentTime || 0;
}
defineExpose({ pause });
function loaded() {
  if (!video.value) return;
  aspect.value = video.value.videoWidth / video.value.videoHeight || 16 / 9;
  if (props.initialTime) {
    video.value.currentTime = Math.min(props.initialTime, video.value.duration);
  }
}
function position(event: PointerEvent) {
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect();
  return {
    x: ((event.clientX - bounds.left) / bounds.width) * 100,
    y: ((event.clientY - bounds.top) / bounds.height) * 100,
  };
}
function begin(event: PointerEvent) {
  if (!props.drawing || props.regions.length >= 8 || event.button !== 0) return;
  event.preventDefault();
  pause();
  (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
  start.value = end.value = position(event);
}
function finish(event: PointerEvent) {
  if (!start.value) return;
  const region = drawnRegion(start.value, position(event));
  start.value = end.value = null;
  if (region) emit("add", region);
}
function regionStyle(region: WatermarkRegion) {
  return {
    left: `${region.x}%`,
    top: `${region.y}%`,
    width: `${region.width}%`,
    height: `${region.height}%`,
  };
}
</script>

<template>
  <div ref="stage" class="watermark-stage" :class="{ expanded }">
    <div
      class="watermark-canvas"
      :class="{ drawing }"
      :style="canvasStyle"
      @pointerdown="begin"
      @pointermove="start && (end = position($event))"
      @pointerup="finish"
      @pointercancel="start = end = null"
    >
      <video
        v-if="materialId && !videoError"
        ref="video"
        :key="materialId"
        :src="media(materialId)"
        controls
        preload="auto"
        playsinline
        @loadedmetadata="loaded"
        @error="videoError = true"
      />
      <span v-else class="watermark-placeholder">{{
        videoError ? "视频无法播放，可按区域示意框选" : "原视频画面"
      }}</span>
      <div
        v-for="(region, index) in regions"
        :key="index"
        class="watermark-box"
        :style="regionStyle(region)"
      >
        <span>{{ index + 1 }}</span>
      </div>
      <div
        v-if="draft"
        class="watermark-box draft"
        :style="regionStyle(draft)"
      />
      <div v-if="drawing" class="watermark-draw-layer" />
    </div>
  </div>
</template>

<style scoped>
.watermark-stage {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  margin: 12px auto;
}
.watermark-stage.expanded {
  height: 100%;
  min-height: 0;
  margin: 0;
}
.watermark-canvas {
  position: relative;
  flex-shrink: 0;
  overflow: hidden;
  border-radius: 8px;
  background: #1b283d;
}
.watermark-canvas video {
  display: block;
  width: 100%;
  height: 100%;
}
.watermark-canvas.drawing {
  cursor: crosshair;
  touch-action: none;
  user-select: none;
}
.watermark-placeholder {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  padding: 16px;
  text-align: center;
  color: #c3cfe2;
  font-size: 13px;
}
.watermark-box {
  position: absolute;
  pointer-events: none;
  border: 2px solid #f2b53f;
  background: #f2b53f30;
  box-sizing: border-box;
}
.watermark-box span {
  position: absolute;
  top: 0;
  left: 0;
  background: #f2b53f;
  color: #1b283d;
  padding: 0 4px;
  font-size: 11px;
}
.watermark-box.draft {
  border-style: dashed;
}
.watermark-draw-layer {
  position: absolute;
  inset: 0;
}
</style>
