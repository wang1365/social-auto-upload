<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { cornerRegion, type WatermarkRegion } from "../watermark";
import WatermarkCanvas from "./WatermarkCanvas.vue";

const config = defineModel<Record<string, any>>({ required: true });
const props = defineProps<{ materialId?: number }>();
const regions = computed<WatermarkRegion[]>(
  () => config.value.watermarkRegions || [],
);
const aspect = ref(16 / 9);
const inlineCanvas = ref<InstanceType<typeof WatermarkCanvas>>();
const editorCanvas = ref<InstanceType<typeof WatermarkCanvas>>();
const editorOpen = ref(false);
const settingsOpen = ref(false);
const editorRegions = ref<WatermarkRegion[]>([]);
const initialTime = ref(0);
const drawing = ref(false);
const corner = ref("top-right");
watch(
  () => props.materialId,
  () => {
    aspect.value = 16 / 9;
    editorOpen.value = false;
    settingsOpen.value = false;
  },
);
function enable(value: boolean) {
  config.value = {
    ...config.value,
    watermarkEnabled: value,
    watermarkRegions:
      value && !regions.value.length ? [cornerRegion()] : [...regions.value],
  };
  settingsOpen.value = value;
}
function add(region: WatermarkRegion) {
  if (regions.value.length >= 8) return;
  config.value = {
    ...config.value,
    watermarkRegions: [...regions.value, region],
  };
}
function remove(index: number) {
  config.value = {
    ...config.value,
    watermarkRegions: regions.value.filter((_, i) => i !== index),
  };
}
function openEditor() {
  initialTime.value = inlineCanvas.value?.pause() || 0;
  editorRegions.value = regions.value.map((region) => ({ ...region }));
  drawing.value = editorRegions.value.length < 8;
  editorOpen.value = true;
}
function addDrawn(region: WatermarkRegion) {
  if (editorRegions.value.length < 8) editorRegions.value.push(region);
  drawing.value = false;
}
function toggleDrawing() {
  editorCanvas.value?.pause();
  drawing.value = !drawing.value;
}
function applyRegions() {
  config.value = {
    ...config.value,
    watermarkRegions: editorRegions.value.map((region) => ({ ...region })),
  };
  editorOpen.value = false;
}
const fields = [
  { key: "x", label: "距左" },
  { key: "y", label: "距上" },
  { key: "width", label: "宽度" },
  { key: "height", label: "高度" },
] as const;
function maximum(region: WatermarkRegion, key: keyof WatermarkRegion) {
  return (
    100 -
    (key === "x"
      ? region.width
      : key === "y"
        ? region.height
        : key === "width"
          ? region.x
          : region.y)
  );
}
</script>

<template>
  <section class="watermark-options">
    <div class="watermark-heading">
      <div>
        <strong>去水印</strong>
        <p class="muted small">修复指定区域内固定位置的 Logo 或文字</p>
      </div>
      <el-switch
        :model-value="!!config.watermarkEnabled"
        aria-label="去水印"
        @change="enable(Boolean($event))"
      />
    </div>
    <el-button
      v-if="config.watermarkEnabled"
      size="small"
      @click="settingsOpen = true"
      >设置去水印区域</el-button
    >
    <el-dialog
      v-if="config.watermarkEnabled"
      v-model="settingsOpen"
      title="去水印设置"
      width="min(860px, 94vw)"
      append-to-body
      destroy-on-close
      :close-on-click-modal="false"
    >
      <template v-if="config.watermarkEnabled">
        <p class="muted small">
          区域按原视频画面的百分比定位，建议比水印略大。复杂背景可能留下修复痕迹，请先预览效果。
        </p>
        <div class="watermark-toolbar">
          <el-select
            v-model="corner"
            aria-label="水印常见位置"
            style="width: 110px"
          >
            <el-option label="右上角" value="top-right" /><el-option
              label="左上角"
              value="top-left"
            />
            <el-option label="右下角" value="bottom-right" /><el-option
              label="左下角"
              value="bottom-left"
            />
          </el-select>
          <el-button
            :disabled="regions.length >= 8"
            @click="add(cornerRegion(corner))"
            >添加区域</el-button
          >
          <el-button @click="openEditor">在画面上框选</el-button>
        </div>
        <p v-if="!materialId" class="muted small">
          下方为区域示意。可按百分比配置；本地素材支持在原视频上框选和预览。
        </p>
        <p class="muted small">点击“在画面上框选”可打开全屏编辑。</p>
        <WatermarkCanvas
          ref="inlineCanvas"
          v-model:aspect="aspect"
          :material-id="materialId"
          :regions="regions"
        />
        <p v-if="!regions.length" class="watermark-error">
          请添加至少一个水印区域。
        </p>
        <div
          v-for="(region, index) in regions"
          :key="index"
          class="watermark-region"
        >
          <div class="watermark-heading">
            <strong>区域 {{ index + 1 }}</strong
            ><el-button
              text
              type="danger"
              :aria-label="`删除水印区域 ${index + 1}`"
              @click="remove(index)"
              >删除</el-button
            >
          </div>
          <div class="watermark-fields">
            <label v-for="field in fields" :key="field.key"
              ><span>{{ field.label }} (%)</span>
              <el-input-number
                v-model="region[field.key]"
                :min="field.key === 'x' || field.key === 'y' ? 0 : 0.5"
                :max="maximum(region, field.key)"
                :precision="2"
                :step="1"
                :value-on-clear="field.key === 'x' || field.key === 'y' ? 0 : 1"
                controls-position="right"
                :aria-label="`水印区域 ${index + 1} ${field.label}`"
              />
            </label>
          </div>
        </div>
      </template>
      <template #footer>
        <el-button type="primary" @click="settingsOpen = false">完成</el-button>
      </template>
    </el-dialog>
    <el-dialog
      v-model="editorOpen"
      title="全屏框选水印区域"
      class="watermark-editor"
      fullscreen
      append-to-body
      destroy-on-close
      :close-on-click-modal="false"
    >
      <template v-if="editorOpen">
        <div class="watermark-editor-toolbar">
          <el-button
            :type="drawing ? 'primary' : 'default'"
            :disabled="!drawing && editorRegions.length >= 8"
            @click="toggleDrawing"
          >
            {{ drawing ? "退出框选，调整播放位置" : "继续框选" }}
          </el-button>
          <span>{{
            drawing
              ? "按住并拖动画面添加区域，建议比水印略大。"
              : "可拖动视频进度条，再点击“继续框选”。"
          }}</span>
          <span>{{ editorRegions.length }} / 8 个区域</span>
        </div>
        <div class="watermark-editor-content">
          <div class="watermark-editor-stage">
            <WatermarkCanvas
              ref="editorCanvas"
              v-model:aspect="aspect"
              :material-id="materialId"
              :regions="editorRegions"
              :drawing="drawing"
              :initial-time="initialTime"
              expanded
              @add="addDrawn"
            />
          </div>
          <aside class="watermark-editor-regions" aria-label="框选区域调整">
            <p class="muted small">
              区域按原画面比例定位，可在此微调；确认后应用到本次配置。
            </p>
            <p v-if="!editorRegions.length" class="muted small">
              请在左侧画面拖动框选水印。
            </p>
            <div
              v-for="(region, index) in editorRegions"
              :key="index"
              class="watermark-region"
            >
              <div class="watermark-heading">
                <strong>区域 {{ index + 1 }}</strong>
                <el-button
                  text
                  type="danger"
                  :aria-label="`删除水印区域 ${index + 1}`"
                  @click="editorRegions.splice(index, 1)"
                  >删除</el-button
                >
              </div>
              <div class="watermark-fields">
                <label v-for="field in fields" :key="field.key">
                  <span>{{ field.label }} (%)</span>
                  <el-input-number
                    v-model="region[field.key]"
                    :min="field.key === 'x' || field.key === 'y' ? 0 : 0.5"
                    :max="maximum(region, field.key)"
                    :precision="2"
                    :step="1"
                    :value-on-clear="
                      field.key === 'x' || field.key === 'y' ? 0 : 1
                    "
                    controls-position="right"
                    :aria-label="`水印区域 ${index + 1} ${field.label}`"
                  />
                </label>
              </div>
            </div>
          </aside>
        </div>
      </template>
      <template #footer>
        <el-button @click="editorOpen = false">取消</el-button>
        <el-button
          type="primary"
          :disabled="!editorRegions.length"
          @click="applyRegions"
          >确认区域</el-button
        >
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.watermark-options {
  border-bottom: 1px solid #e7edf5;
  padding: 12px 0;
}
.watermark-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.watermark-heading p {
  margin-top: 4px;
}
.watermark-heading strong {
  font-size: 13px;
}
.watermark-toolbar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin: 12px 0;
}
.watermark-toolbar .el-button + .el-button {
  margin-left: 0;
}
.watermark-region {
  border-top: 1px solid #e7edf5;
  padding: 8px 0;
}
.watermark-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.watermark-fields label {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  font-size: 12px;
}
.watermark-fields .el-input-number {
  width: 120px;
}
.watermark-error {
  color: #d55353;
  font-size: 12px;
}
.watermark-editor-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding-bottom: 12px;
  font-size: 13px;
}
.watermark-editor-content {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 280px;
  flex: 1;
  min-height: 0;
  gap: 16px;
}
.watermark-editor-stage {
  min-height: 0;
  min-width: 0;
  background: #101827;
  border-radius: 8px;
  overflow: hidden;
}
.watermark-editor-regions {
  min-height: 0;
  overflow-y: auto;
  padding: 0 8px;
}
.watermark-editor-regions .watermark-fields .el-input-number {
  width: 100%;
}
@media (max-width: 700px) {
  .watermark-editor-content {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) minmax(100px, 24%);
    gap: 8px;
  }
  .watermark-editor-toolbar {
    gap: 6px;
    padding-bottom: 8px;
  }
}
</style>

<style>
.el-dialog.watermark-editor.is-fullscreen {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: none;
  height: 100dvh;
  max-height: none;
  margin: 0;
  border-radius: 0 !important;
  box-sizing: border-box;
}
.watermark-editor > .el-dialog__header,
.watermark-editor > .el-dialog__footer {
  flex-shrink: 0;
}
.watermark-editor > .el-dialog__body {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
@media (max-width: 700px) {
  .el-dialog.watermark-editor.is-fullscreen {
    padding: 12px !important;
  }
  .watermark-editor > .el-dialog__header {
    padding-bottom: 12px;
  }
}
</style>
