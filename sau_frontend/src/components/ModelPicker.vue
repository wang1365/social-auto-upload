<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from "vue";
import type { AutocompleteInstance } from "element-plus";
import type { components } from "../api-schema";
import { post } from "../api";

type Query = components["schemas"]["ModelQuery"];
const props = defineProps<{
  scope: Query["scope"];
  provider?: Query["provider"];
  baseUrl: string;
  apiKey: string;
  clearKey: boolean;
  placeholder: string;
}>();
const model = defineModel<string>({ required: true });
const picker = ref<AutocompleteInstance>();
const models = ref<string[]>([]);
const loading = ref(false);
const hint = ref("");
const error = ref(false);
const filtering = ref(false);
let generation = 0;

function reset() {
  generation++;
  models.value = [];
  hint.value = "";
  loading.value = false;
  picker.value?.close();
}
watch(
  [
    () => props.provider,
    () => props.baseUrl,
    () => props.apiKey,
    () => props.clearKey,
  ],
  reset,
);
onBeforeUnmount(() => generation++);

function suggestions(query: string) {
  const filter = filtering.value ? query.trim().toLowerCase() : "";
  return models.value
    .filter((id) => id.toLowerCase().includes(filter))
    .map((value) => ({ value }));
}

async function refresh() {
  const request = ++generation;
  loading.value = true;
  error.value = false;
  hint.value = "";
  try {
    const body: Query = {
      scope: props.scope,
      provider: props.provider ?? "custom",
      base_url: props.baseUrl.trim(),
      api_key: props.apiKey,
      clear_key: props.clearKey,
    };
    const result = await post<string[]>("/settings/models", body);
    if (request !== generation) return;
    models.value = result;
    hint.value = result.length
      ? "已获取 " +
        result.length +
        " 个模型，可输入关键词筛选。请按用途选择模型。"
      : "未找到可选模型，可手动填写模型名称或接入点 ID。";
    if (result.length) {
      filtering.value = false;
      picker.value?.focus();
    }
  } catch (e) {
    if (request !== generation) return;
    error.value = true;
    hint.value = e instanceof Error ? e.message : "模型查询失败，请手动填写";
  } finally {
    if (request === generation) loading.value = false;
  }
}
</script>

<template>
  <div class="model-picker">
    <el-autocomplete
      ref="picker"
      v-model="model"
      :placeholder="placeholder"
      :fetch-suggestions="suggestions"
      :debounce="80"
      clearable
      @focus="filtering = false"
      @input="filtering = true"
    />
    <el-button :loading="loading" :disabled="!baseUrl.trim()" @click="refresh">
      {{ models.length ? "刷新模型" : "查询模型" }}
    </el-button>
  </div>
  <span v-if="hint" class="model-hint" :class="{ error }" role="status">{{
    hint
  }}</span>
</template>

<style scoped>
.model-picker {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  width: 100%;
}
.model-hint {
  font-size: 12px;
  color: var(--text-3);
  line-height: 1.6;
  margin-top: 5px;
}
.error {
  color: var(--danger);
}
</style>
