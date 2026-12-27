<script setup lang="ts">
import { computed } from "vue";

const config = defineModel<Record<string, any>>({ required: true });
const fixed = computed(() => config.value.trimMode === "fixed");
const fixedFields = [
  { key: "trimHeadSeconds", label: "删除片头" },
  { key: "trimTailSeconds", label: "删除片尾" },
];
const randomFields = [
  { key: "trimHeadMin", label: "片头最少" },
  { key: "trimHeadMax", label: "片头最多" },
  { key: "trimTailMin", label: "片尾最少" },
  { key: "trimTailMax", label: "片尾最多" },
];
</script>

<template>
  <section class="processing-option-card" :class="{ 'is-on': config.trimEnabled }">
    <div class="processing-option-head">
      <div class="processing-option-label">
        <strong>片头与片尾裁剪</strong>
        <span class="processing-option-hint">
          {{ fixed ? "按原片时长裁剪，填 0 保留该端" : "在指定范围内随机删除首尾片段" }}
        </span>
      </div>
      <el-switch v-model="config.trimEnabled" aria-label="片头与片尾裁剪" />
    </div>
    <template v-if="config.trimEnabled">
      <el-radio-group v-if="config.trimMode" v-model="config.trimMode" size="small" aria-label="裁剪方式">
        <el-radio-button value="fixed">固定秒数</el-radio-button>
        <el-radio-button value="random">随机范围</el-radio-button>
      </el-radio-group>
      <span v-else class="muted small">重启本机服务并刷新页面后可使用固定秒数。</span>
      <div class="parameter-grid">
        <label v-for="field in fixed ? fixedFields : randomFields" :key="field.key">
          <span class="param-label">{{ field.label }}（秒）</span>
          <span class="param-control">
            <el-input-number
              v-model="config[field.key]"
              :aria-label="field.label"
              :min="0"
              :max="fixed ? undefined : 10"
              :step="0.1"
              :value-on-clear="0"
              controls-position="right"
              size="small"
            />
          </span>
        </label>
      </div>
    </template>
  </section>
</template>
