<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, post } from "../api";
import { act, platformNames, state } from "../state";
import { musicDefaults, type AudioAsset } from "../audio-edit";
import type { Recipe } from "../automation";
const recipe = defineModel<Recipe>({ required: true });
defineProps<{ correcting?: boolean }>();
const logos = ref<{ name: string; asset_id: string }[]>([]);
const music = ref<AudioAsset[]>([]);
const templates = ref<{ name: string; recipe: Recipe }[]>([]);
onMounted(() =>
  act(async () => {
    logos.value = await api("/logos");
    music.value = (
      await api<{ items: AudioAsset[] }>("/audio?page_size=100")
    ).items;
    templates.value = await api("/agent/templates");
  }),
);
function load(name: string) {
  const template = templates.value.find((t) => t.name === name);
  if (template) recipe.value = JSON.parse(JSON.stringify(template.recipe));
}
async function save() {
  const result = await ElMessageBox.prompt(
    "同名模板会更新已有配置",
    "保存处理模板",
    { inputPattern: /\S/, inputErrorMessage: "请填写模板名" },
  ).catch(() => null);
  if (result)
    await act(async () => {
      templates.value = await post("/agent/templates", {
        name: result.value,
        recipe: recipe.value,
      });
      ElMessage.success("已保存模板");
    });
}
</script>
<template>
  <div class="recipe">
    <div class="line">
      <strong>处理与分发</strong
      ><el-select placeholder="应用模板" style="width: 175px" @change="load"
        ><el-option
          v-for="t in templates"
          :key="t.name"
          :value="t.name" /></el-select
      ><el-button @click="save">保存模板</el-button>
    </div>
    <div>
      <el-checkbox v-if="!correcting" v-model="recipe.detect"
        >识别并修复固定水印</el-checkbox
      ><el-checkbox v-model="recipe.use_defaults"
        >应用设置中的画面预处理</el-checkbox
      >
    </div>
    <div class="line">
      <el-select
        v-model="recipe.logo_id"
        placeholder="不添加 Logo"
        clearable
        value-on-clear=""
        ><el-option
          v-for="l in logos"
          :key="l.asset_id"
          :label="l.name"
          :value="l.asset_id"
      /></el-select>
      <el-select
        :model-value="recipe.audio_edit?.audio_id"
        placeholder="不添加配乐"
        clearable
        @change="
          (v: number | undefined) =>
            (recipe.audio_edit = v ? musicDefaults(v) : null)
        "
        ><el-option
          v-for="m in music"
          :key="m.id"
          :label="m.name"
          :value="m.id"
      /></el-select>
    </div>
    <div v-if="recipe.logo_id" class="line">
      <label
        v-for="k in ['logo_x', 'logo_y', 'logo_width', 'logo_opacity'] as const"
        :key="k"
        >{{
          {
            logo_x: "距左",
            logo_y: "距上",
            logo_width: "宽度",
            logo_opacity: "不透明度",
          }[k]
        }}
        %<el-input-number
          v-model="recipe[k]"
          size="small"
          :min="k === 'logo_width' ? 2 : 0"
          :max="100"
      /></label>
    </div>
    <el-select v-if="recipe.audio_edit" v-model="recipe.audio_edit.mode"
      ><el-option label="混合原声" value="mix" /><el-option
        label="替换原声"
        value="replace"
    /></el-select>
    <el-select
      v-model="recipe.account_ids"
      multiple
      placeholder="预选发布账号，也可在审核时选择"
      ><el-option
        v-for="a in state.accounts"
        :key="a.id"
        :value="a.id"
        :label="platformNames[a.type] + ' · ' + a.userName"
    /></el-select>
    <el-input
      v-model="recipe.instructions"
      placeholder="文案要求，如简洁客观、保留技术名词"
      maxlength="1000"
    />
  </div>
</template>
<style scoped>
.recipe {
  display: grid;
  gap: 12px;
  margin: 16px 0;
}
.line {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.line > .el-select {
  flex: 1;
  min-width: 150px;
}
.line label {
  display: grid;
  gap: 4px;
  font-size: 12px;
}
</style>
