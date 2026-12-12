<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { CopyDocument } from "@element-plus/icons-vue";
import { api, type Task, type TaskEvent, type Material } from "../api";
import {
  act,
  accountLogin,
  date,
  drawerTask,
  isActive,
  kindLabels,
  platformNames,
  previewMaterial,
  cancelTask,
  stoppingTasks,
  retry,
  retryable,
  state,
  statusLabels,
  taskTitleOf,
} from "../state";
const task = ref<Task | null>(null);
const logs = ref<TaskEvent[]>([]);
const subtitle = ref("");
const detailsOpen = ref(false);
interface DownloadFailure {
  code: string;
  message: string;
  stage: string;
  httpStatus?: number | null;
  subtitleLanguage?: string | null;
  suggestions: string[];
  detail: string;
}
const failure = computed(
  () => task.value?.result.failure as DownloadFailure | undefined,
);
const hasPublishJobs = computed(() => {
  const jobs = task.value?.payload.publish_jobs;
  return Array.isArray(jobs) && jobs.length > 0;
});
const account = computed(() =>
  state.accounts.find((a) => a.id === task.value?.account_id),
);
const child = computed(() =>
  state.tasks.find(
    (t) => t.parent_id === task.value?.id && t.kind === "processing",
  ),
);
const publishChildren = computed(() =>
  state.tasks.filter(
    (t) => t.parent_id === task.value?.id && t.kind === "publish",
  ),
);
/** 标题已改为真实视频名，来源链接始终单独展示，便于复制核对。 */
const sourceUrl = computed(() => {
  const url = task.value?.payload.url;
  return typeof url === "string" ? url : "";
});
let timer: ReturnType<typeof setInterval> | null = null;
let generation = 0;
let logCursor = 0;
async function load(id: string, version: number) {
  const [item, events] = await Promise.all([
    api<Task>(`/tasks/${id}`),
    api<TaskEvent[]>(`/tasks/${id}/logs?after=${logCursor}`),
  ]);
  if (version !== generation) return;
  task.value = item;
  if (events.length) logCursor = events[events.length - 1].id;
  const existing = new Set(logs.value.map((event) => event.id));
  logs.value = [
    ...logs.value,
    ...events.filter((e) => e.event === "log" && !existing.has(e.id)),
  ].slice(-1000);
}
watch(drawerTask, (id) => {
  generation++;
  logCursor = 0;
  task.value = null;
  logs.value = [];
  subtitle.value = "";
  detailsOpen.value = false;
  if (timer) clearInterval(timer);
  if (id) {
    const version = generation;
    act(() => load(id, version));
    timer = setInterval(() => {
      if (drawerTask.value === id) load(id, version).catch(() => {});
    }, 2000);
  }
});
onUnmounted(() => {
  if (timer) clearInterval(timer);
});
async function preview(id: number) {
  await act(async () => {
    previewMaterial.value = await api<Material>(`/materials/${id}`);
  });
}
async function showSubtitle(id: number) {
  await act(async () => {
    subtitle.value =
      (await api<{ text: string }>(`/materials/${id}/subtitle`)).text ||
      "此素材没有字幕";
  });
}
async function cancel() {
  if (task.value) {
    const id = task.value.id;
    await cancelTask(task.value);
    await act(() => load(id, generation));
  }
}
async function copyLink() {
  const link = sourceUrl.value || task.value?.title || "";
  if (!link) return;
  try {
    await navigator.clipboard.writeText(link);
    ElMessage.success("链接已复制");
  } catch {
    ElMessage.warning("浏览器未授权剪贴板，请手动复制");
  }
}
</script>

<template>
  <el-drawer
    :model-value="!!drawerTask"
    title="任务详情"
    size="600px"
    destroy-on-close
    @close="drawerTask = null"
  >
    <div v-if="task" class="task-detail">
      <header class="detail-heading">
        <div class="detail-heading-meta">
          <span class="status-pill" :class="task.status"
            ><i></i>{{ statusLabels[task.status] }}</span
          >
          <span class="source-tag">{{ kindLabels[task.kind] }}</span>
          <span v-if="account" class="muted small"
            >{{ platformNames[account.type] }} / {{ account.userName }}</span
          >
        </div>
        <h2 :title="task.title">{{ taskTitleOf(task) }}</h2>
        <p v-if="sourceUrl" class="detail-url">
          <span class="ellipsis">{{ sourceUrl }}</span>
          <button class="text-link small" type="button" @click="copyLink">
            <el-icon><CopyDocument /></el-icon>复制
          </button>
        </p>
      </header>
      <div
        v-if="isActive(task) || task.progress !== null || task.phase"
        class="detail-progress"
      >
        <div class="detail-progress-head">
          <strong>{{ task.phase }}</strong>
          <span v-if="task.progress !== null" class="muted small"
            >{{ Math.round(task.progress) }}%</span
          >
        </div>
        <el-progress
          v-if="task.progress !== null"
          :percentage="Math.min(100, Math.max(0, task.progress))"
          :stroke-width="4"
          :show-text="false"
        />
        <p v-if="isActive(task)" class="muted small">
          可以离开此页面，任务会在后台继续。
        </p>
      </div>
      <div
        v-if="task.kind === 'login' && task.result.qrcode && isActive(task)"
        class="qr-panel"
      >
        <img :src="String(task.result.qrcode)" alt="账号登录二维码" />
        <p>
          打开{{ account ? platformNames[account.type] : "对应平台" }}
          App，扫码登录
        </p>
        <span class="muted small"
          >请在手机上确认登录，二维码更新后会自动刷新。</span
        >
      </div>
      <el-alert
        v-if="task.status === 'unknown'"
        type="warning"
        title="请先到对应平台核实结果，避免重复发布。"
        :closable="false"
        show-icon
      />
      <el-alert
        v-if="task.result.retry_status"
        type="info"
        :title="
          task.result.retry_status === 'succeeded'
            ? '此任务的后续重试已成功。'
            : '此任务的后续重试结果待核实，请先到平台确认。'
        "
        :closable="false"
        show-icon
      />
      <el-alert
        v-if="task.error"
        :title="failure?.message || task.error"
        type="error"
        :closable="false"
        show-icon
      />
      <section
        v-if="failure"
        class="download-failure"
        aria-label="下载失败原因"
      >
        <dl class="detail-meta">
          <dt>失败环节</dt>
          <dd>{{ failure.stage }}</dd>
          <template v-if="failure.httpStatus"
            ><dt>HTTP 状态</dt>
            <dd>{{ failure.httpStatus }}</dd></template
          >
          <template v-if="failure.subtitleLanguage"
            ><dt>字幕语言</dt>
            <dd>{{ failure.subtitleLanguage }}</dd></template
          >
          <dt>错误代码</dt>
          <dd>{{ failure.code }}</dd>
        </dl>
        <strong>处理建议</strong>
        <ol>
          <li v-for="suggestion in failure.suggestions" :key="suggestion">
            {{ suggestion }}
          </li>
        </ol>
        <strong>原始错误详情</strong>
        <pre class="technical-detail">{{ failure.detail }}</pre>
        <p v-if="hasPublishJobs" class="muted small">
          此下载失败，后续发布任务尚未创建。重新尝试会沿用本次字幕与发布配置；如需取消字幕，请返回新建发布重新提交。
        </p>
      </section>
      <dl class="detail-meta detail-meta-grid">
        <div>
          <dt>创建</dt>
          <dd>{{ date(task.created_at) }}</dd>
        </div>
        <div>
          <dt>更新</dt>
          <dd>{{ date(task.updated_at) }}</dd>
        </div>
        <div v-if="account">
          <dt>账号</dt>
          <dd>{{ account.userName }}</dd>
        </div>
      </dl>
      <div v-if="child" class="info-box">
        <span>后续视频处理</span
        ><button class="text-link" @click="drawerTask = child.id">
          {{ statusLabels[child.status] }} · {{ child.phase }} →
        </button>
      </div>
      <div v-if="publishChildren.length" class="info-box">
        <strong>后续发布任务（{{ publishChildren.length }}）</strong>
        <p v-for="job in publishChildren" :key="job.id">
          <button class="text-link" @click="drawerTask = job.id">
            {{ platformNames[Number(job.payload.platform)] }} ·
            {{ job.payload.account_name }} · {{ statusLabels[job.status] }} →
          </button>
        </p>
      </div>
      <video
        v-if="task.result.audioPreview"
        :src="`/api/v2/audio-previews/${task.id}/video`"
        controls
        class="dialog-video"
      />
      <pre v-if="subtitle" class="subtitle-content">{{ subtitle }}</pre>
      <el-collapse
        ><el-collapse-item title="运行日志" name="logs"
          ><div class="log-list">
            <p v-for="event in logs" :key="event.id">
              <time>{{ date(event.created_at) }}</time>{{ event.data.message }}
            </p>
            <el-empty
              v-if="!logs.length"
              description="暂时没有日志"
              :image-size="48"
            /></div></el-collapse-item
      ></el-collapse>
      <button
        v-if="task.detail && !failure"
        class="text-link muted small"
        @click="detailsOpen = !detailsOpen"
      >
        {{ detailsOpen ? "收起技术详情" : "展开技术详情" }}
      </button>
      <pre v-if="detailsOpen && !failure" class="technical-detail">{{
        task.detail
      }}</pre>
    </div>
    <el-skeleton v-else :rows="6" animated />
    <template v-if="task" #footer>
      <div class="detail-actions">
        <el-button v-if="retryable(task)" type="primary" @click="retry(task)"
          >重新尝试</el-button
        ><el-button v-if="task.status === 'queued'" @click="cancel"
          >取消等待</el-button
        ><el-button
          v-if="task.status === 'running'"
          type="danger"
          :loading="stoppingTasks.has(task.id)"
          @click="cancel"
          >终止任务</el-button
        ><el-button
          v-if="task.kind === 'login' && !isActive(task) && account"
          @click="accountLogin(account, true)"
          >打开浏览器登录</el-button
        ><el-button
          v-if="task.result.materialId"
          @click="preview(Number(task.result.materialId))"
          >查看视频</el-button
        ><el-button
          v-if="task.result.sourceMaterialId"
          @click="preview(Number(task.result.sourceMaterialId))"
          >查看原视频</el-button
        ><el-button
          v-if="
            task.result.processedMaterialId || child?.result.processedMaterialId
          "
          @click="
            preview(
              Number(
                task.result.processedMaterialId ||
                  child?.result.processedMaterialId,
              ),
            )
          "
          >查看处理结果</el-button
        ><el-button
          v-if="task.result.materialId"
          @click="showSubtitle(Number(task.result.materialId))"
          >查看字幕</el-button
        >
      </div>
    </template>
  </el-drawer>
</template>
<style scoped>
.download-failure {
  margin: var(--space-2) 0;
  padding: var(--space-3);
  border: 1px solid #f0d9d6;
  border-radius: var(--radius-md);
  background: var(--danger-weak);
  font-size: var(--fs-1);
}
.download-failure .detail-meta {
  margin: 0 0 var(--space-2);
  gap: 4px;
}
.download-failure ol {
  padding-left: var(--space-4);
  line-height: 1.6;
}
.download-failure .technical-detail {
  margin-bottom: 0;
  color: var(--text-2);
}
.detail-heading-meta {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-2);
}
.detail-url {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  padding: 6px var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  color: var(--text-3);
  font-size: var(--fs-1);
  margin-top: var(--space-2);
}
.detail-url .text-link {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.detail-progress-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
}
.detail-meta-grid {
  display: flex;
  gap: var(--space-5);
  margin: var(--space-3) 0;
  grid-template-columns: none;
}
.detail-meta-grid > div {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.detail-meta-grid dt {
  font-size: var(--fs-1);
  color: var(--text-4);
}
.detail-meta-grid dd {
  font-size: var(--fs-1);
  color: var(--text-2);
}
</style>
