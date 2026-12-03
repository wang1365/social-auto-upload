<script setup lang="ts">
import { onUnmounted, ref, watch } from "vue";
import { media, post, prefix } from "../api";
import { ElMessage } from "element-plus";

const props = defineProps<{ materialId: number; showCrops?: boolean }>();
const cover = defineModel<string | null>({ default: null });
const emit = defineEmits<{ busy: [value: boolean] }>();
const video = ref<HTMLVideoElement>();
const time = ref(0),
  duration = ref(0),
  busy = ref(false),
  failed = ref(false);
let revision = 0;
onUnmounted(() => {
  revision++;
  emit("busy", false);
});
watch(
  () => props.materialId,
  () => {
    revision++;
    time.value = duration.value = 0;
    failed.value = false;
    busy.value = false;
    emit("busy", false);
  },
);
function seek(value: number) {
  if (video.value && duration.value) video.value.currentTime = value;
}
async function choose() {
  if (busy.value) return;
  const version = ++revision,
    id = props.materialId;
  video.value?.pause();
  const seconds = Math.max(
    0,
    duration.value ? Math.min(time.value, duration.value - 0.001) : time.value,
  );
  busy.value = true;
  emit("busy", true);
  try {
    const result = await post<{ id: string }>(`/materials/${id}/covers`, {
      time: seconds,
    });
    if (version !== revision || id !== props.materialId) return;
    cover.value = result.id;
    ElMessage.success("封面已选定，上传时将使用此画面");
  } catch (error) {
    if (version === revision) ElMessage.error((error as Error).message);
  } finally {
    if (version === revision) {
      busy.value = false;
      emit("busy", false);
    }
  }
}
const image = (variant = "source") =>
  `${prefix}/materials/${props.materialId}/covers/${cover.value}?variant=${variant}`;
</script>

<template>
  <div class="cover-picker">
    <div class="section-heading">
      <h2>设置视频封面</h2>
      <span class="muted small">从最终视频选取一帧</span>
    </div>
    <video
      ref="video"
      :key="materialId"
      :src="media(materialId)"
      controls
      preload="metadata"
      @loadedmetadata="
        duration = Number.isFinite(video!.duration) ? video!.duration : 0
      "
      @timeupdate="time = video!.currentTime"
      @error="failed = true"
    />
    <p v-if="failed" class="muted small">
      当前浏览器无法播放此格式，可以填写秒数提取封面，或先生成兼容预览查看画面。
    </p>
    <el-slider
      v-if="duration"
      :model-value="time"
      :max="Math.max(0, duration - 0.001)"
      :step="0.05"
      aria-label="封面时间轴"
      :disabled="busy"
      @input="
        (v: number | number[]) => {
          time = Number(v);
          seek(time);
        }
      "
    />
    <div class="cover-controls">
      <label>封面时间（秒）</label
      ><el-input-number
        v-model="time"
        :min="0"
        :max="duration ? Math.max(0, duration - 0.001) : undefined"
        :precision="2"
        :step="0.1"
        :disabled="busy"
        aria-label="封面时间（秒）"
        @change="(v: number | undefined) => seek(v || 0)"
      />
      <el-button type="primary" :loading="busy" @click="choose"
        >使用当前画面作为封面</el-button
      >
      <el-button v-if="cover" :disabled="busy" @click="cover = null"
        >使用平台默认封面</el-button
      >
    </div>
    <div v-if="cover" class="cover-results">
      <figure>
        <img :src="image()" alt="已选视频封面" />
        <figcaption>已选封面</figcaption>
      </figure>
      <template v-if="showCrops">
        <figure>
          <img :src="image('portrait')" alt="抖音竖版封面" />
          <figcaption>抖音竖版 · 3:4</figcaption>
        </figure>
        <figure>
          <img :src="image('landscape')" alt="抖音横版封面" />
          <figcaption>抖音横版 · 4:3</figcaption>
        </figure>
      </template>
    </div>
    <p class="muted small">
      {{
        cover
          ? "抖音使用上方居中裁剪的横竖封面；快手、小红书使用已选画面，平台可能继续裁剪。"
          : "不选帧时使用平台默认封面。"
      }}
    </p>
  </div>
</template>

<style scoped>
.cover-picker video {
  width: 100%;
  max-height: 390px;
  background: #101828;
  border-radius: 12px;
}
.cover-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 12px 0;
}
.cover-controls .el-button + .el-button {
  margin-left: 0;
}
.cover-results {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
figure {
  margin: 0;
  max-width: 31%;
}
figure img {
  max-width: 100%;
  max-height: 180px;
  object-fit: contain;
  border: 1px solid var(--border);
  border-radius: 8px;
}
figcaption {
  font-size: 12px;
  color: #667085;
}
</style>
