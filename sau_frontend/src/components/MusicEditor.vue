<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { api, post, prefix, type Task } from "../api";
import { act } from "../state";
import { musicDefaults, type AudioAsset, type AudioEdit } from "../audio-edit";
import MusicLibrary from "./MusicLibrary.vue";
const model = defineModel<AudioEdit | null | undefined>();
const props = defineProps<{
  showBatch?: boolean;
  materialId?: number;
  preprocess?: boolean;
  processingConfig?: Record<string, any>;
}>();
const emit = defineEmits<{ applyAll: [value: AudioEdit | null] }>();
const opened = ref(false),
  picker = ref(false),
  name = ref(""),
  preview = ref(""),
  previewOpen = ref(false),
  generating = ref(false);
let revision = 0,
  timer: ReturnType<typeof setTimeout> | undefined;
const draft = computed({
  get: () => model.value,
  set: (value) => (model.value = value),
});
watch(
  () => model.value?.audio_id,
  async (id) => {
    name.value = "";
    if (id)
      await act(async () => {
        const asset = await api<AudioAsset>(`/audio/${id}`);
        if (model.value?.audio_id === id) name.value = asset.name;
      });
  },
  { immediate: true },
);
watch(
  () =>
    JSON.stringify([
      model.value,
      props.materialId,
      props.preprocess,
      props.processingConfig,
    ]),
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
function choose(asset: AudioAsset) {
  model.value = model.value
    ? { ...model.value, audio_id: asset.id, start: 0 }
    : musicDefaults(asset.id);
  name.value = asset.name;
  picker.value = false;
  opened.value = true;
}
async function generate() {
  if (!props.materialId || !model.value) return;
  const generation = ++revision;
  generating.value = true;
  preview.value = "";
  const result = await act(async () => {
    const created = await post<{ id: string }>("/audio-previews", {
      material_id: props.materialId,
      audio_edit: model.value,
      preprocess: !!props.preprocess,
      processing_config: props.processingConfig,
    });
    async function poll() {
      if (generation !== revision) return;
      try {
        const task = await api<Task>(`/tasks/${created.id}`);
        if (generation !== revision) return;
        if (task.status === "succeeded") {
          preview.value = `${prefix}/audio-previews/${created.id}/video`;
          previewOpen.value = true;
          generating.value = false;
        } else if (
          ["failed", "cancelled", "interrupted"].includes(task.status)
        ) {
          generating.value = false;
          throw new Error(task.error || "试听生成失败");
        } else timer = setTimeout(() => act(poll), 1000);
      } catch (error) {
        if (generation === revision) generating.value = false;
        throw error;
      }
    }
    await poll();
    return true;
  });
  if (!result && generation === revision) generating.value = false;
}
</script>
<template>
  <div class="music-edit-row">
    <span class="muted small">背景音乐</span
    ><span class="music-name small">{{ model ? name : "未添加" }}</span>
    <el-button
      size="small"
      @click="model ? (opened = true) : (picker = true)"
      >{{ model ? "配乐设置" : "添加音乐" }}</el-button
    >
    <el-button v-if="model" size="small" text @click="model = null"
      >移除</el-button
    >
    <slot name="batch"
      ><el-button
        v-if="showBatch"
        size="small"
        text
        @click="emit('applyAll', model ? { ...model } : null)"
        >应用到全部</el-button
      ></slot
    >
  </div>
  <el-drawer
    v-model="opened"
    title="背景音乐"
    size="min(520px,96vw)"
    append-to-body
    destroy-on-close
  >
    <template v-if="draft">
      <div class="music-choice">
        <strong>{{ name }}</strong><el-button @click="picker = true"
          >更换音乐</el-button
        >
      </div>
      <audio
        :src="`${prefix}/audio/${draft.audio_id}/stream`"
        controls
        style="width: 100%; margin: 12px 0"
      />
      <el-form label-position="top" class="music-form">
        <el-form-item label="原声处理"
          ><el-radio-group v-model="draft.mode"
            ><el-radio-button value="mix">混合原声</el-radio-button
            ><el-radio-button value="replace"
              >替换原声</el-radio-button
            ></el-radio-group
          ></el-form-item
        >
        <el-form-item v-if="draft.mode === 'mix'" label="原声音量"
          ><el-slider
            v-model="draft.original_volume"
            :min="0"
            :max="100"
            show-input
            aria-label="原声音量"
        /></el-form-item>
        <el-form-item label="音乐音量"
          ><el-slider
            v-model="draft.music_volume"
            :min="0"
            :max="100"
            show-input
            aria-label="音乐音量"
        /></el-form-item>
        <div class="music-grid">
          <el-form-item label="音乐起点（秒）"
            ><el-input-number
              v-model="draft.start"
              :min="0"
              :step="1"
              aria-label="音乐起点" /></el-form-item
          ><el-form-item label="循环补足视频"
            ><el-switch v-model="draft.loop" aria-label="循环补足视频"
          /></el-form-item>
          <el-form-item label="淡入（秒）"
            ><el-input-number
              v-model="draft.fade_in"
              :min="0"
              :max="5"
              :step="0.1"
              aria-label="音乐淡入" /></el-form-item
          ><el-form-item label="淡出（秒）"
            ><el-input-number
              v-model="draft.fade_out"
              :min="0"
              :max="5"
              :step="0.1"
              aria-label="音乐淡出"
          /></el-form-item>
        </div>
      </el-form>
      <div class="info-box">
        音乐从视频开头加入，按成片时长裁切。关闭循环时音乐播完后停止，不缩短视频。
      </div>
      <el-button :disabled="!materialId" :loading="generating" @click="generate"
        >生成前 20 秒成片试听</el-button
      >
      <p v-if="!materialId" class="muted small">
        链接视频下载后可在素材库生成成片试听，目前可单独试听音乐。
      </p>
      <el-button v-if="preview" @click="previewOpen = true"
        >查看成片试听</el-button
      >
    </template>
    <template #footer
      ><el-button type="primary" @click="opened = false"
        >完成配置</el-button
      ></template
    >
  </el-drawer>
  <el-dialog
    v-model="previewOpen"
    title="配乐成片试听 · 前 20 秒"
    width="min(800px,94vw)"
    append-to-body
    destroy-on-close
  >
    <video
      v-if="previewOpen && preview"
      :src="preview"
      controls
      autoplay
      class="dialog-video"
      style="max-height: 60dvh"
    />
  </el-dialog>
  <el-dialog
    v-model="picker"
    title="选择背景音乐"
    width="min(850px,96vw)"
    append-to-body
    destroy-on-close
  >
    <div class="music-picker">
      <MusicLibrary selecting :selected-id="model?.audio_id" @choose="choose" />
    </div>
  </el-dialog>
</template>
<style scoped>
.music-edit-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px solid #e7edf5;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.music-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 40px;
}
.music-choice {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
}
.music-picker {
  height: min(490px, 65dvh);
  display: flex;
}
.music-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 12px;
}
.music-form .el-form-item {
  margin-bottom: 10px;
}
.music-edit-row .el-button + .el-button {
  margin-left: 0;
}
</style>
