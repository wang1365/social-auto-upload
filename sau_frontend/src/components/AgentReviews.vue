<script setup lang="ts">
import { ref, computed } from "vue";
import { ElMessage } from "element-plus";
import { post, media, prefix } from "../api";
import { act, confirm, state, platformNames } from "../state";
import { approval, type Review } from "../automation";
const props = defineProps<{ items: Review[] }>();
const emit = defineEmits<{ edit: [review: Review]; reload: [] }>();
const selected = ref<number[]>([]);
const chosen = computed(() =>
  props.items.filter((i) => selected.value.includes(i.id)),
);
const busy = ref(false);
const times = ref<Record<number, number>>({});
function scheduleText(item: Review) {
  if (!item.schedule_at) return "审核通过后按设置排程";
  return new Date(item.schedule_at * 1000).toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
function platforms(item: Review) {
  return [
    ...new Set(
      state.accounts
        .filter((a) => item.account_ids.includes(a.id))
        .map((a) => a.type),
    ),
  ];
}
async function submit(items: Review[]) {
  if (busy.value || !items.length) return;
  const count = items.reduce((n, i) => n + i.account_ids.length, 0);
  if (
    items.some(
      (i) =>
        !i.account_ids.length ||
        i.account_ids.some(
          (id) => !state.accounts.some((a) => a.id === id && a.status === 1),
        ),
    )
  )
    return ElMessage.warning("请为每条作品选择有效账号");
  const snapshot = JSON.parse(JSON.stringify(approval(items)));
  if (
    !(await confirm(
      "确认向所选账号发布 " +
        items.length +
        " 条作品，共 " +
        count +
        " 个发布任务？请确认拥有素材加工与发布权限。",
      "确认正式发布",
    ))
  )
    return;
  busy.value = true;
  try {
    await act(async () => {
      await post("/reviews/approve", snapshot);
      selected.value = [];
      emit("reload");
      ElMessage.success("已提交，请在自动化任务查看平台回执");
    });
  } finally {
    busy.value = false;
  }
}
async function cover(item: Review, platform: number) {
  await act(async () => {
    const result = await post<{ id: string }>(
      "/materials/" + item.final + "/covers",
      { time: times.value[item.id] || 0 },
    );
    item.copies[platform].cover_id = result.id;
  });
}
async function skip(item: Review) {
  if (await confirm("跳过此作品？原片与成片都会保留。"))
    await act(async () => {
      await post("/workflows/" + item.id + "/cancel");
      emit("reload");
    });
}
</script>
<template>
  <el-empty
    v-if="!items.length"
    description="暂无待审核成片，处理完成的作品将出现在这里"
  />
  <div v-else class="review-list">
    <div class="row">
      <strong>{{ items.length }} 条待审核</strong
      ><el-button
        type="primary"
        :disabled="!chosen.length"
        :loading="busy"
        @click="submit(chosen)"
        >批量确认发布 · {{ chosen.length }}</el-button
      >
    </div>
    <section
      class="panel"
      v-for="item in items"
      :key="item.id + '-' + item.version"
    >
      <div class="row">
        <el-checkbox v-model="selected" :value="item.id" :label="item.id"
          ><strong>#{{ item.id }} {{ item.title }}</strong></el-checkbox
        >
        <a v-if="item.url" :href="item.url" target="_blank" rel="noreferrer"
          >查看来源</a
        >
      </div>
      <p class="muted">
        {{
          item.score != null ? item.score + " 分 · " + item.reason + " · " : ""
        }}{{ item.regions.length }} 处修复 ·
        {{ item.recipe.logo_id ? "已添加 Logo" : "未添加 Logo" }} ·
        {{ item.recipe.audio_edit ? "已配乐" : "未配乐" }}
      </p>
      <p class="schedule-note">
        确认后计划时间：{{ scheduleText(item) }} ·
        {{ item.simulation ? "当前为模拟运行" : "按账号真实发布权限执行" }}
      </p>
      <div class="videos">
        <div v-for="(id, index) in [item.original, item.final]" :key="index">
          <p>{{ index ? "成片" : "原片" }}</p>
          <video :src="media(id)" controls preload="metadata" />
        </div>
      </div>
      <el-select multiple v-model="item.account_ids" placeholder="选择发布账号"
        ><el-option
          v-for="a in state.accounts"
          :key="a.id"
          :label="
            platformNames[a.type] +
            ' · ' +
            a.userName +
            (a.status === 1 ? '' : '（需登录）')
          "
          :disabled="a.status !== 1"
          :value="a.id"
      /></el-select>
      <div v-for="p in platforms(item)" :key="p" class="copy">
        <strong>{{ platformNames[p] }}</strong>
        <el-input
          v-model="item.copies[p].title"
          maxlength="200"
          placeholder="标题"
        />
        <el-input
          v-if="p !== 2"
          v-model="item.copies[p].description"
          type="textarea"
          placeholder="正文"
          autosize
        />
        <el-select
          v-model="item.copies[p].tags"
          multiple
          allow-create
          filterable
          default-first-option
          placeholder="输入话题并回车"
        />
        <div class="row" v-if="p !== 2">
          <span class="muted">封面时间（秒）</span
          ><el-input-number
            v-model="times[item.id]"
            :min="0"
            :step="0.5"
            size="small"
          /><el-button size="small" @click="cover(item, p)">提取封面</el-button>
          <template v-if="item.copies[p].cover_id"
            ><img
              width="85"
              :src="
                prefix +
                '/materials/' +
                item.final +
                '/covers/' +
                item.copies[p].cover_id
              "
            /><el-button text @click="item.copies[p].cover_id = null"
              >移除</el-button
            ></template
          >
        </div>
      </div>
      <div class="row">
        <el-button @click="emit('edit', item)">重新处理</el-button
        ><el-button text @click="skip(item)">跳过</el-button
        ><el-button type="primary" :loading="busy" @click="submit([item])"
          >确认发布</el-button
        >
      </div>
    </section>
  </div>
</template>
<style scoped>
.review-list,
.copy {
  display: grid;
  gap: 12px;
}
.schedule-note {
  color: var(--brand);
  margin: 0;
}
.panel {
  padding: 20px;
  display: grid;
  gap: 14px;
  min-width: 0;
}
.videos {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.videos video {
  width: 100%;
  max-height: 315px;
  background: var(--text-1);
  border-radius: 8px;
}
.row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.row > strong,
.row > .el-checkbox {
  margin-right: auto;
  max-width: 85%;
  overflow: hidden;
}
.row > .el-button--primary {
  margin-left: auto;
}
.copy {
  background: var(--surface-2);
  border-radius: 8px;
  padding: 16px;
}
.review-list {
  grid-template-columns: minmax(0, 1fr);
}
@media (max-width: 650px) {
  .videos {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
