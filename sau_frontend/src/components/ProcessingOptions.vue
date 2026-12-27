<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { processingGroups } from "../processing-options";
import { api, media, post, prefix, type Task } from "../api";
import { act } from "../state";
import WatermarkOptions from "./WatermarkOptions.vue";
import LogoOptions from "./LogoOptions.vue";
import TrimOptions from "./TrimOptions.vue";
import "../processing-layout.css";
const config = defineModel<Record<string, any>>({ required: true });
const props = defineProps<{ materialId?: number; inlinePreview?: boolean }>();
const emit = defineEmits<{
  preview: [url: string];
  "preview-clear": [];
}>();
const preview = ref(""),
  previewOpen = ref(false),
  stylePreviewOpen = ref(false),
  generating = ref(false);
const stylePreviewVideo = computed(() =>
  props.materialId ? media(props.materialId) : "",
);
const stylePreviewText = computed(() => {
  if (config.value.subtitleDisplayMode === "english")
    return "This is a subtitle style preview";
  if (config.value.subtitleDisplayMode === "bilingual")
    return "This is a subtitle style preview\n这是字幕样式预览";
  return "这是字幕样式预览";
});
const stylePreviewStyle = computed(() => {
  const size = Math.max(10, Math.min(72, Number(config.value.subtitleFontSize) || 18));
  const margin = Math.max(12, Math.min(120, Number(config.value.subtitleMarginV) || 42));
  const outline = Math.max(0, Math.min(8, Number(config.value.subtitleOutlineWidth) || 0));
  const outlineColor = config.value.subtitleOutlineColor || "#000000";
  const shadows = outline
    ? [-1, 0, 1]
        .flatMap((x) => [-1, 0, 1].map((y) => `${x * outline}px ${y * outline}px 0 ${outlineColor}`))
        .join(",")
    : "none";
  return {
    color: config.value.subtitlePrimaryColor || "#FFFFFF",
    fontFamily: config.value.subtitleFontName || "Arial",
    fontSize: `${size}px`,
    bottom: `${margin}px`,
    textShadow: shadows,
  };
});
let revision = 0,
  timer: ReturnType<typeof setTimeout> | undefined;
watch(
  () => JSON.stringify([config.value, props.materialId]),
  () => {
    revision++;
    clearTimeout(timer);
    generating.value = false;
    preview.value = "";
    emit("preview-clear");
    previewOpen.value = false;
    stylePreviewOpen.value = false;
  },
);
onUnmounted(() => {
  revision++;
  clearTimeout(timer);
});
async function generatePreview() {
  if (!props.materialId) return;
  const generation = ++revision;
  generating.value = true;
  preview.value = "";
  const started = await act(async () => {
    const created = await post<{ id: string }>("/processing-previews", {
      material_id: props.materialId,
      processing_config: config.value,
    });
    async function poll() {
      if (generation !== revision) return;
      try {
        const task = await api<Task>(`/tasks/${created.id}`);
        if (generation !== revision) return;
        if (task.status === "succeeded") {
          preview.value = `${prefix}/processing-previews/${created.id}/video`;
          emit("preview", preview.value);
          if (!props.inlinePreview) previewOpen.value = true;
          generating.value = false;
        } else if (
          ["failed", "cancelled", "interrupted"].includes(task.status)
        ) {
          generating.value = false;
          throw new Error(task.error || "预处理预览生成失败");
        } else timer = setTimeout(() => act(poll), 1000);
      } catch (error) {
        if (generation === revision) generating.value = false;
        throw error;
      }
    }
    await poll();
    return true;
  });
  if (!started && generation === revision) generating.value = false;
}
</script>

<template>
  <p class="processing-options-note muted small">
    仅用于本次任务，不覆盖全局设置。背景音乐与画面预处理可分别配置。
  </p>
  <div class="processing-globals">
    <label class="processing-global">
      <span>编码方式</span>
      <el-select
        v-model="config.hardwareMode"
        aria-label="本次编码方式"
        class="processing-global-select"
        size="small"
      >
        <el-option label="处理器（CPU）" value="cpu" />
        <el-option label="显卡加速（GPU）" value="gpu" />
      </el-select>
    </label>
    <label class="processing-global">
      <span>扫光效果</span>
      <el-switch v-model="config.lightSweep" aria-label="扫光效果" />
    </label>
    <div v-if="materialId" class="processing-global-actions">
      <span class="muted small">含去水印、Logo 与本次画面参数</span>
      <el-button
        size="small"
        @click="stylePreviewOpen = true"
        >预览字幕样式</el-button
      >
      <el-button size="small" :loading="generating" @click="generatePreview"
        >生成前 10 秒预览</el-button
      >
    </div>
    <div v-else class="processing-global-actions">
      <el-button size="small" @click="stylePreviewOpen = true"
        >预览字幕样式</el-button
      >
    </div>
  </div>
  <div class="processing-options processing-layout">
    <TrimOptions v-model="config" />
    <div
      class="processing-option-card processing-option-card-watermark"
      :class="{ 'is-expanded': config.watermarkEnabled }"
    >
      <WatermarkOptions v-model="config" :material-id="materialId" />
    </div>
    <div
      class="processing-option-card processing-option-card-logo"
      :class="{ 'is-expanded': config.logoEnabled }"
    >
      <LogoOptions v-model="config" :material-id="materialId" />
    </div>
    <section
      class="processing-option-card processing-option-card-subtitle"
      :class="{ 'is-on': config.subtitleEnabled }"
    >
      <div class="processing-option-head">
        <div class="processing-option-label">
          <strong>语音自动字幕</strong>
          <span class="processing-option-hint">识别语音并烧录到画面，关闭后收起字幕设置</span>
        </div>
        <el-switch v-model="config.subtitleEnabled" aria-label="语音自动字幕" />
      </div>
      <div v-if="config.subtitleEnabled" class="subtitle-controls">
        <label>
          <span class="param-label">识别语言</span>
          <el-select v-model="config.subtitleLanguage" size="small">
            <el-option label="自动识别" value="auto" />
            <el-option label="英语" value="en" />
            <el-option label="中文" value="zh" />
          </el-select>
        </label>
        <label>
          <span class="param-label">展示语言</span>
          <el-select v-model="config.subtitleDisplayMode" size="small">
            <el-option label="中文" value="chinese" />
            <el-option label="英文" value="english" />
            <el-option label="中英双文" value="bilingual" />
          </el-select>
        </label>
        <label>
          <span class="param-label">翻译风格</span>
          <el-select v-model="config.subtitleTranslationStyle" size="small">
            <el-option label="游戏口吻" value="game" />
            <el-option label="直译" value="literal" />
          </el-select>
        </label>
        <label>
          <span class="param-label">识别模型</span>
          <el-select v-model="config.subtitleModel" size="small">
            <el-option label="快速（tiny.en）" value="tiny.en" />
            <el-option label="平衡（base.en）" value="base.en" />
            <el-option label="准确（small.en）" value="small.en" />
            <el-option label="高准确（medium.en）" value="medium.en" />
          </el-select>
        </label>
        <label>
          <span class="param-label">字体</span>
          <el-select v-model="config.subtitleFontName" size="small">
            <el-option label="Arial" value="Arial" />
            <el-option label="微软雅黑" value="Microsoft YaHei" />
            <el-option label="黑体" value="SimHei" />
            <el-option label="思源黑体" value="Noto Sans CJK SC" />
          </el-select>
        </label>
        <label class="subtitle-number-control">
          <span class="param-label">字号</span>
          <el-input-number v-model="config.subtitleFontSize" :min="10" :max="72" :step="1" size="small" controls-position="right" />
        </label>
        <label>
          <span class="param-label">文字颜色</span>
          <el-color-picker v-model="config.subtitlePrimaryColor" size="small" />
        </label>
        <label>
          <span class="param-label">描边颜色</span>
          <el-color-picker v-model="config.subtitleOutlineColor" size="small" />
        </label>
        <label class="subtitle-number-control">
          <span class="param-label">描边宽度</span>
          <el-input-number v-model="config.subtitleOutlineWidth" :min="0" :max="8" :step="1" size="small" controls-position="right" />
        </label>
        <label class="subtitle-number-control">
          <span class="param-label">底部距离</span>
          <el-input-number v-model="config.subtitleMarginV" :min="0" :max="240" :step="1" size="small" controls-position="right" />
        </label>
      </div>
    </section>
    <section
      v-for="group in processingGroups"
      :key="group.key"
      class="processing-option-card"
      :class="{ 'is-on': config[group.key] }"
    >
      <div class="processing-option-head">
        <div class="processing-option-label">
          <strong>{{ group.label }}</strong>
          <span class="processing-option-hint">{{ group.hint }}</span>
        </div>
        <el-switch v-model="config[group.key]" :aria-label="group.label" />
      </div>
      <div v-if="config[group.key]" class="parameter-grid">
        <label v-for="field in group.fields" :key="field.key">
          <span class="param-label"
            >{{ field.label
            }}<template v-if="field.unit">（{{ field.unit }}）</template></span
          >
          <span class="param-control">
            <el-input-number
              v-model="config[field.key]"
              :min="field.min"
              :max="field.max"
              :step="field.step"
              :aria-label="field.label"
              controls-position="right"
              size="small"
            />
          </span>
        </label>
      </div>
    </section>
  </div>
  <el-dialog
    v-model="previewOpen"
    title="预处理效果预览"
    width="min(780px,94vw)"
    append-to-body
    destroy-on-close
  >
    <video
      v-if="previewOpen && preview"
      :src="preview"
      controls
      autoplay
      playsinline
      style="width: 100%; max-height: 65vh"
    />
  </el-dialog>
  <el-dialog
    v-model="stylePreviewOpen"
    title="字幕样式预览"
    width="min(760px,94vw)"
    append-to-body
    destroy-on-close
  >
    <div class="subtitle-style-preview">
      <video
        v-if="stylePreviewVideo"
        :src="stylePreviewVideo"
        muted
        autoplay
        loop
        playsinline
      />
      <div v-else class="subtitle-style-placeholder">字幕样式预览</div>
      <div class="subtitle-style-caption" :style="stylePreviewStyle">
        {{ stylePreviewText }}
      </div>
    </div>
    <p class="muted small subtitle-style-note">
      这里只预览字体、颜色、大小和位置，不会执行语音识别或翻译。实际处理时请打开“语音自动字幕”。
    </p>
  </el-dialog>
</template>

<style scoped>
.processing-option-head strong {
  font-size: 13px;
}
.processing-preview-action {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.subtitle-controls {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  align-items: end;
  gap: 10px;
  margin-top: 10px;
}
.subtitle-controls label {
  display: grid;
  gap: 4px;
  min-width: 130px;
}
.subtitle-number-control {
  min-width: 112px !important;
}
.subtitle-style-preview {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  border-radius: 8px;
  background: #17253a;
}
.subtitle-style-preview video,
.subtitle-style-placeholder {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
  background: #17253a;
}
.subtitle-style-placeholder {
  display: grid;
  place-items: center;
  color: #93a4bc;
  font-size: 20px;
}
.subtitle-style-caption {
  position: absolute;
  left: 5%;
  right: 5%;
  text-align: center;
  line-height: 1.25;
  white-space: pre-line;
  font-weight: 500;
  pointer-events: none;
}
.subtitle-style-note {
  margin-top: 10px;
}
</style>
