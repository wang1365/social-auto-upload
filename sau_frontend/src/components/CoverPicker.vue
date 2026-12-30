<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { api, media, post, prefix } from "../api";
import { ElMessage } from "element-plus";

const props = defineProps<{ materialId: number; douyin?: boolean }>();
const cover = defineModel<string | null>({ default: null });
/** 抖音横封面：与主封面（竖 3:4）取不同画面 */
const landscape = defineModel<string | null>("landscape", { default: null });
const emit = defineEmits<{ busy: [value: boolean] }>();
const video = ref<HTMLVideoElement>();
const imageInput = ref<HTMLInputElement>();
const time = ref(0),
  duration = ref(0),
  busy = ref(false),
  failed = ref(false),
  /* 草稿里已有横封面时，重新进入页面应直接展示双封面槽位 */
  dual = ref(!!landscape.value);
let revision = 0;

const seconds = computed(() =>
  Math.max(
    0,
    duration.value ? Math.min(time.value, duration.value - 0.001) : time.value,
  ),
);
const image = (coverId: string | null | undefined, variant = "source") =>
  `${prefix}/materials/${props.materialId}/covers/${coverId}?variant=${variant}`;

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
    dual.value = false;
    landscape.value = null;
    emit("busy", false);
  },
);
// 平台默认封面（cover 为空）时双封面没有意义
watch(cover, (value) => {
  if (!value && dual.value) {
    dual.value = false;
    landscape.value = null;
  }
});
function seek(value: number) {
  if (video.value && duration.value) video.value.currentTime = value;
}
function setBusy(value: boolean) {
  busy.value = value;
  emit("busy", value);
}
async function create(at: number) {
  const version = revision,
    id = props.materialId;
  const result = await post<{ id: string }>(`/materials/${id}/covers`, {
    time: Math.max(0, Math.min(at, duration.value ? duration.value - 0.001 : at)),
  });
  if (version !== revision || id !== props.materialId) return null;
  return result.id;
}
async function choose() {
  if (busy.value) return;
  video.value?.pause();
  setBusy(true);
  try {
    const id = await create(seconds.value);
    if (!id) return;
    cover.value = id;
    ElMessage.success("封面已选定，上传时将使用此画面");
  } catch (error) {
    if (revision === revision) ElMessage.error((error as Error).message);
  } finally {
    setBusy(false);
  }
}
/** 第二张封面默认取靠后的画面，且与主封面错开，避免两张一模一样 */
async function suggestSecond() {
  const base = duration.value
    ? Math.max(0.1, Math.min(duration.value * 0.6, duration.value - 0.05))
    : seconds.value + 1;
  return Math.abs(base - seconds.value) < 0.4
    ? Math.min(base + 1, duration.value ? duration.value - 0.05 : base + 1)
    : base;
}
async function toggleDual(value: boolean) {
  if (busy.value) return;
  if (!value) {
    dual.value = false;
    landscape.value = null;
    return;
  }
  setBusy(true);
  try {
    /* defineModel 的读值要等父级 prop 回传才更新，这里用局部变量接力 */
    let portrait = cover.value;
    if (!portrait) {
      portrait = await create(seconds.value);
      if (!portrait) return;
      cover.value = portrait;
    }
    let wide = landscape.value;
    if (!wide) {
      wide = await create(await suggestSecond());
      if (!wide) return;
      landscape.value = wide;
      ElMessage.success("已按两个不同画面各选一张封面，可分别替换");
    }
    /* 拿到第二张才进入双封面，避免出现空白槽位 */
    dual.value = !!wide;
  } catch (error) {
    dual.value = false;
    landscape.value = null;
    ElMessage.error((error as Error).message);
  } finally {
    setBusy(false);
  }
}
async function replace(slot: "portrait" | "landscape") {
  if (busy.value) return;
  video.value?.pause();
  setBusy(true);
  try {
    const id = await create(seconds.value);
    if (!id) return;
    if (slot === "portrait") cover.value = id;
    else landscape.value = id;
    ElMessage.success(
      slot === "portrait" ? "竖封面已替换" : "横封面已替换",
    );
  } catch (error) {
    ElMessage.error((error as Error).message);
  } finally {
    setBusy(false);
  }
}
function openCompose() {
  if (!cover.value || busy.value) return;
  imageInput.value?.click();
}
async function compose(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file || !cover.value || busy.value) return;
  setBusy(true);
  try {
    const form = new FormData();
    form.append("cover_id", cover.value);
    form.append("image", file);
    const result = await api<{ id: string }>(
      `/materials/${props.materialId}/covers/compose`,
      { method: "POST", body: form },
    );
    cover.value = result.id;
    landscape.value = null;
    dual.value = false;
    ElMessage.success("抖音合成封面已生成");
  } catch (error) {
    ElMessage.error((error as Error).message);
  } finally {
    setBusy(false);
  }
}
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
      <el-button
        v-if="douyin"
        :disabled="busy || !cover"
        @click="openCompose"
        >上下合成抖音封面</el-button
      >
      <input
        ref="imageInput"
        class="cover-upload-input"
        type="file"
        accept="image/jpeg,image/png,image/webp,image/bmp"
        @change="compose"
      />
      <a
        v-if="cover"
        class="cover-download"
        :href="image(cover) + '&download=true'"
        download="douyin-cover.jpg"
        >下载当前封面</a
      >
    </div>
    <div v-if="douyin" class="dual-toggle">
      <el-checkbox
        :model-value="dual"
        :disabled="busy"
        aria-label="抖音双封面"
        @change="(value: boolean) => toggleDual(value)"
        >抖音双封面</el-checkbox
      >
      <span class="muted small"
        >横竖各放一张，覆盖横版与竖版两个曝光场景；开启后自动各选一帧</span
      >
    </div>
    <div v-if="dual && cover" class="dual-slots">
      <figure>
        <img :src="image(cover, 'portrait')" alt="抖音竖版封面" />
        <figcaption>
          <span>竖封面 · 3:4</span>
          <el-button
            link
            type="primary"
            size="small"
            :disabled="busy"
            @click="replace('portrait')"
            >用当前画面替换</el-button
          >
        </figcaption>
      </figure>
      <figure>
        <img
          v-if="landscape"
          :src="image(landscape, 'landscape')"
          alt="抖音横版封面"
        />
        <figcaption>
          <span>横封面 · 4:3</span>
          <el-button
            link
            type="primary"
            size="small"
            :disabled="busy"
            @click="replace('landscape')"
            >用当前画面替换</el-button
          >
        </figcaption>
      </figure>
    </div>
    <div v-else-if="cover" class="cover-results">
      <figure>
        <img :src="image(cover)" alt="已选视频封面" />
        <figcaption>已选封面</figcaption>
      </figure>
      <template v-if="douyin">
        <figure>
          <img :src="image(cover, 'portrait')" alt="抖音竖版封面" />
          <figcaption>抖音竖版 · 3:4</figcaption>
        </figure>
        <figure>
          <img :src="image(cover, 'landscape')" alt="抖音横版封面" />
          <figcaption>抖音横版 · 4:3</figcaption>
        </figure>
      </template>
    </div>
    <p class="muted small">
      {{
        dual
          ? "抖音横竖两个封面位分别使用上面两张；只选一张时横版也用它。"
          : cover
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
.cover-upload-input {
  display: none;
}
.cover-download {
  color: var(--el-color-primary);
  font-size: 13px;
  text-decoration: none;
}
.dual-toggle {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.dual-slots {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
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
.dual-slots figure {
  max-width: none;
}
figure img {
  max-width: 100%;
  max-height: 180px;
  object-fit: contain;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.dual-slots figure img {
  width: 100%;
  height: 150px;
  object-fit: contain;
  background: var(--surface-3);
}
figcaption {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
  color: #667085;
}
</style>
