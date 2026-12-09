<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { api } from "../api";
import { act } from "../state";
import { fitLogo, logoImage, type Logo, type LogoOverlay } from "../logo";
import LogoCanvas from "./LogoCanvas.vue";

const config = defineModel<Record<string, any>>({ required: true });
const props = defineProps<{ materialId?: number }>();
const logos = ref<Logo[]>([]),
  open = ref(false),
  aspect = ref(16 / 9);
const draft = ref<LogoOverlay>({
  assetId: "",
  x: 3,
  y: 3,
  width: 22,
  opacity: 85,
});
const overlay = computed<LogoOverlay | null>(
  () => config.value.logoOverlay || null,
);
const current = computed(() =>
  logos.value.find((row) => row.asset_id === overlay.value?.assetId),
);
const draftLogo = computed(() =>
  logos.value.find((row) => row.asset_id === draft.value.assetId),
);
const draftAspect = computed(() =>
  draftLogo.value ? draftLogo.value.width / draftLogo.value.height : 1000 / 260,
);
async function refresh() {
  await act(async () => {
    logos.value = await api<Logo[]>("/logos");
    if (config.value.logoEnabled && !overlay.value && logos.value[0])
      select(logos.value[0].asset_id);
  });
}
onMounted(refresh);
watch(
  () => props.materialId,
  () => {
    open.value = false;
    aspect.value = 16 / 9;
  },
);
function enable(value: boolean) {
  const selection =
    overlay.value ||
    (logos.value[0]
      ? {
          assetId: logos.value[0].asset_id,
          x: 3,
          y: 3,
          width: 22,
          opacity: 85,
        }
      : null);
  config.value = {
    ...config.value,
    logoEnabled: value,
    logoOverlay: selection,
  };
}
function select(assetId: string) {
  config.value = {
    ...config.value,
    logoOverlay: { assetId, x: 3, y: 3, width: 22, opacity: 85 },
  };
}
function edit() {
  if (overlay.value) {
    draft.value = { ...overlay.value };
    open.value = true;
  }
}
function fit() {
  const next = fitLogo(draft.value, draftAspect.value, aspect.value);
  draft.value = {
    assetId: next.assetId,
    x: next.x,
    y: next.y,
    width: next.width,
    opacity: next.opacity,
  };
}
function corner(value: string) {
  const next = fitLogo(draft.value, draftAspect.value, aspect.value);
  draft.value = {
    ...draft.value,
    x: value.endsWith("right") ? Math.max(0, 97 - next.width) : 3,
    y: value.startsWith("bottom") ? Math.max(0, 97 - next.height) : 3,
  };
  fit();
}
function apply() {
  fit();
  config.value = { ...config.value, logoOverlay: { ...draft.value } };
  open.value = false;
}
</script>

<template>
  <section class="logo-options" aria-label="添加 Logo 水印">
    <div class="logo-heading">
      <div>
        <strong>添加 Logo 水印</strong>
        <p class="muted small">个人品牌标识，可拖拽、等比缩放并调整透明度。</p>
      </div>
      <el-switch
        :model-value="!!config.logoEnabled"
        aria-label="添加 Logo 水印"
        @update:model-value="enable(!!$event)"
      />
    </div>
    <div v-if="config.logoEnabled" class="logo-select-row">
      <el-select
        :model-value="overlay?.assetId"
        aria-label="选择 Logo 水印"
        placeholder="选择已制作的 Logo"
        style="width: min(280px, 100%)"
        @visible-change="$event && refresh()"
        @update:model-value="select"
      >
        <el-option
          v-if="overlay && !current"
          :value="overlay.assetId"
          label="已保存的 Logo 版本"
        />
        <el-option
          v-for="row in logos"
          :key="row.id"
          :value="row.asset_id"
          :label="row.name"
        />
      </el-select>
      <img
        v-if="overlay"
        class="selected-logo"
        :src="logoImage(overlay.assetId)"
        alt="已选 Logo"
      />
      <el-button :disabled="!overlay" @click="edit">拖拽调整 Logo</el-button>
      <router-link to="/logos">制作 / 管理 Logo</router-link>
      <p v-if="!overlay" class="danger-text small">
        请先选择 Logo，或前往 Logo 水印菜单制作。
      </p>
      <p v-else class="muted small logo-summary">
        距左 {{ overlay.x.toFixed(1) }}% · 距上 {{ overlay.y.toFixed(1) }}% ·
        宽度 {{ overlay.width.toFixed(1) }}% · 不透明度 {{ overlay.opacity }}%
      </p>
    </div>
  </section>
  <el-dialog
    v-model="open"
    title="调整 Logo 水印"
    fullscreen
    append-to-body
    destroy-on-close
    class="logo-placement-dialog"
    :close-on-click-modal="false"
  >
    <div class="logo-placement">
      <div class="logo-placement-stage">
        <LogoCanvas
          v-if="open"
          v-model="draft"
          v-model:aspect="aspect"
          :material-id="materialId"
          :image-aspect="draftAspect"
        />
      </div>
      <aside class="logo-placement-tools" aria-label="Logo 位置与大小">
        <strong>位置与大小</strong>
        <p class="muted small">
          拖动 Logo 移动位置，拖动右下角等比缩放。方向键微调位置。
        </p>
        <label v-if="!materialId"
          >画面比例<el-select
            v-model="aspect"
            aria-label="Logo 示意画面比例"
            @change="fit"
            ><el-option label="横屏 16:9" :value="16 / 9" /><el-option
              label="竖屏 9:16"
              :value="9 / 16" /><el-option
              label="方形 1:1"
              :value="1" /></el-select
        ></label>
        <label
          >距左（%）<el-input-number
            v-model="draft.x"
            :min="0"
            :max="100"
            :step="1"
            :precision="1"
            aria-label="Logo 距左"
            controls-position="right"
            @change="fit"
        /></label>
        <label
          >距上（%）<el-input-number
            v-model="draft.y"
            :min="0"
            :max="100"
            :step="1"
            :precision="1"
            aria-label="Logo 距上"
            controls-position="right"
            @change="fit"
        /></label>
        <label
          >宽度占比（%）<el-slider
            v-model="draft.width"
            :min="2"
            :max="100"
            :step="0.5"
            show-input
            aria-label="Logo 宽度占比"
            @input="fit"
        /></label>
        <label
          >不透明度（%）<el-slider
            v-model="draft.opacity"
            :min="0"
            :max="100"
            show-input
            aria-label="Logo 不透明度"
        /></label>
        <div class="logo-corners">
          <el-button size="small" @click="corner('top-left')">左上</el-button
          ><el-button size="small" @click="corner('top-right')">右上</el-button
          ><el-button size="small" @click="corner('bottom-left')"
            >左下</el-button
          ><el-button size="small" @click="corner('bottom-right')"
            >右下</el-button
          >
        </div>
        <p class="muted small">
          Logo 在画面处理后叠加，原视频保留。确认后可生成前 10 秒预览查看效果。
        </p>
      </aside>
    </div>
    <template #footer
      ><el-button @click="open = false">取消调整</el-button
      ><el-button type="primary" @click="apply"
        >确认 Logo 位置</el-button
      ></template
    >
  </el-dialog>
</template>

<style scoped>
.logo-options {
  padding: 10px 0;
  border-bottom: 1px solid #e7edf5;
}
.logo-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.logo-heading strong {
  font-size: 13px;
}
.logo-heading p {
  margin: 4px 0;
}
.logo-select-row {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  padding-top: 10px;
}
.selected-logo {
  width: 115px;
  height: 40px;
  object-fit: contain;
  background: #1c3043;
  border-radius: 5px;
  padding: 4px;
}
.logo-summary {
  width: 100%;
  margin: 0;
}
.logo-placement {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 290px;
  gap: 20px;
  height: 100%;
  min-height: 0;
}
.logo-placement-stage {
  min-width: 0;
  min-height: 0;
  padding: 30px 18px;
  background: #0d1622;
  border-radius: 10px;
}
.logo-placement-tools {
  overflow-y: auto;
  padding: 6px 12px 6px 0;
}
.logo-placement-tools label {
  display: block;
  margin: 16px 0;
  color: #475467;
  font-size: 13px;
}
.logo-placement-tools label .el-input-number,
.logo-placement-tools label .el-select {
  width: 100%;
  margin-top: 7px;
}
.logo-corners {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.logo-corners .el-button {
  margin: 0;
}
@media (max-width: 750px) {
  .logo-placement {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(220px, 1fr) minmax(180px, 0.6fr);
    gap: 10px;
  }
  .logo-placement-tools {
    padding: 0 8px;
  }
  .logo-placement-stage {
    padding: 25px 16px;
  }
}
</style>
<style>
.el-dialog.logo-placement-dialog.is-fullscreen {
  display: flex;
  flex-direction: column;
  height: calc(100dvh - 20px);
  width: calc(100vw - 20px);
  margin: 10px;
  border-radius: 12px;
  padding: 18px;
  overflow: hidden;
}
.logo-placement-dialog > .el-dialog__header,
.logo-placement-dialog > .el-dialog__footer {
  flex: 0 0 auto;
}
.logo-placement-dialog > .el-dialog__body {
  flex: 1;
  min-height: 0;
  padding: 8px 0;
}
</style>
