<script setup lang="ts">
import { ref, watch } from "vue";
import { api } from "../api";
import { act } from "../state";
import {
  labels,
  scanActive,
  scanSummary,
  scanTitle,
  type ScanRecord,
  type Subscription,
} from "../automation";

type Video = {
  url: string;
  title: string;
  outcome: "added" | "known" | "duplicate" | "baseline" | null;
  status?: string;
  score?: number | null;
  reason?: string;
};
const outcomes = {
  baseline: "首次记录，未加入选题",
  added: "新增候选",
  known: "已有下载、处理或发布记录",
  duplicate: "已有候选",
};
const props = defineProps<{ sub: Subscription }>();
defineEmits<{ close: [] }>();
const page = ref(1);
const records = ref<ScanRecord[]>([]);
const more = ref(false);
const loading = ref(false);
const expanded = ref("");
const videos = ref<Video[]>([]);
const loadingVideos = ref(false);
const path = "/subscriptions/" + props.sub.id + "/scans";
const time = (value: string) =>
  new Date(value).toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour12: false,
  });
let version = 0;
async function load() {
  const ticket = ++version;
  loading.value = true;
  await act(async () => {
    const data = await api<{ items: ScanRecord[]; has_more: boolean }>(
      path + "?page=" + page.value,
    );
    if (ticket !== version) return;
    records.value = data.items;
    more.value = data.has_more;
    if (expanded.value && data.items.some((r) => r.id === expanded.value))
      await details(expanded.value);
    else expanded.value = "";
  });
  if (ticket === version) loading.value = false;
}
async function details(id: string) {
  expanded.value = id;
  videos.value = [];
  if (!id) return;
  loadingVideos.value = true;
  await act(async () => {
    const data = await api<Video[]>(path + "/" + id);
    if (expanded.value === id) videos.value = data;
  });
  if (expanded.value === id) loadingVideos.value = false;
}
watch(
  [page, () => props.sub.last_scan?.id, () => props.sub.last_scan?.status],
  load,
  { immediate: true },
);
</script>

<template>
  <el-dialog
    :model-value="true"
    title="检查记录"
    width="min(760px, 94vw)"
    top="6vh"
    @closed="$emit('close')"
  >
    <div class="row">
      <strong>{{ sub.config.url }}</strong>
      <el-button size="small" :loading="loading" @click="load"
        >刷新记录</el-button
      >
    </div>
    <div class="history" v-loading="loading">
      <el-empty v-if="!loading && !records.length" description="尚无检查记录" />
      <section v-for="record in records" :key="record.id">
        <div class="row">
          <div>
            <strong>{{ scanTitle(record) }}</strong>
            <span class="muted"> · {{ time(record.created_at) }}</span>
          </div>
          <el-tag
            :type="
              scanActive(record)
                ? 'info'
                : record.status === 'succeeded'
                  ? 'success'
                  : 'warning'
            "
          >
            {{
              scanActive(record)
                ? "检查中"
                : record.status === "succeeded"
                  ? "已完成"
                  : record.status === "cancelled"
                    ? "已取消"
                    : record.status === "interrupted"
                      ? "已中断"
                      : "失败"
            }}
          </el-tag>
        </div>
        <p>{{ scanSummary(record) }}</p>
        <el-button
          v-if="
            record.status === 'succeeded' &&
            (record.found || record.baseline_count)
          "
          link
          type="primary"
          @click="details(expanded === record.id ? '' : record.id)"
        >
          {{
            expanded === record.id
              ? "收起视频"
              : "查看视频（" + (record.found || record.baseline_count) + "）"
          }}
        </el-button>
        <div
          v-if="expanded === record.id"
          v-loading="loadingVideos"
          class="videos"
        >
          <div v-for="video in videos" :key="video.url" class="video">
            <a :href="video.url" target="_blank" rel="noreferrer">{{
              video.title || video.url
            }}</a>
            <div class="muted">
              {{ video.outcome ? outcomes[video.outcome] : "历史视频" }}
              <template v-if="video.status">
                · 当前{{ labels[video.status] }}</template
              >
              <template v-if="video.score != null">
                · {{ video.score }} 分</template
              >
              <template v-if="video.reason"> · {{ video.reason }}</template>
            </div>
          </div>
        </div>
      </section>
    </div>
    <template #footer>
      <el-button :disabled="loading || page === 1" @click="page--"
        >上一页</el-button
      >
      <span class="page">第 {{ page }} 页</span>
      <el-button :disabled="loading || !more" @click="page++">下一页</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  overflow-wrap: anywhere;
}
.history {
  max-height: 58vh;
  overflow-y: auto;
  margin-top: 14px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
section {
  padding: 14px 8px;
  border-top: 1px solid var(--line-1);
}
p {
  margin: 6px 0;
}
.videos {
  margin-top: 8px;
  min-height: 44px;
  background: var(--surface-2);
  border-radius: 8px;
}
.video {
  padding: 8px 12px;
}
.video a {
  color: var(--brand);
}
.page {
  margin: 0 14px;
}
</style>
