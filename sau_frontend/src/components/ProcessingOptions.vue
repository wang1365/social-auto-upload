<script setup lang="ts">
import { onUnmounted, ref, watch } from "vue";
import { processingGroups } from "../processing-options";
import { api, post, prefix, type Task } from "../api";
import { act } from "../state";
import WatermarkOptions from "./WatermarkOptions.vue";
import LogoOptions from "./LogoOptions.vue";
import "../processing-layout.css";
const config = defineModel<Record<string, any>>({ required: true });
const props = defineProps<{ materialId?: number }>();
const preview = ref(""),
  previewOpen = ref(false),
  generating = ref(false);
let revision = 0,
  timer: ReturnType<typeof setTimeout> | undefined;
watch(
  () => JSON.stringify([config.value, props.materialId]),
  () => {
    revision++;
    clearTimeout(timer);
    generating.value = false;
    preview.value = "";
    previewOpen.value = false;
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
          previewOpen.value = true;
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
      <el-button size="small" :loading="generating" @click="generatePreview"
        >生成前 10 秒预览</el-button
      >
    </div>
  </div>
  <div class="processing-options processing-layout">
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
</style>
