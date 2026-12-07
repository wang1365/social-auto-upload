<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { Plus, Refresh, Star } from "@element-plus/icons-vue";
import {
  api,
  post,
  type Favorite,
  type FavoritePage,
  type Material,
  type Task,
} from "../api";
import {
  act,
  confirm,
  date,
  drawerTask,
  previewMaterial,
  refresh,
  statusLabels,
} from "../state";
import { youtubeVideoUrl } from "../youtube-publish";
import { telegramVideoUrl } from "../telegram-publish";
import TaskTable from "../components/TaskTable.vue";

const router = useRouter();
const rows = ref<Favorite[]>([]),
  total = ref(0),
  page = ref(1);
const query = ref(""),
  source = ref(""),
  status = ref("all");
const loading = ref(false),
  saving = ref(false),
  fetching = ref(false),
  downloading = ref(0);
const editing = ref(false),
  editId = ref<number | null>(null);
const form = ref({ url: "", title: "", note: "" });
const preview = ref<Favorite | null>(null),
  history = ref<Favorite | null>(null);
const historyTasks = ref<Task[]>([]);
const names: Record<string, string> = {
  youtube: "YouTube",
  telegram: "Telegram",
  other: "其他网站",
};
const formSource = computed(() =>
  youtubeVideoUrl(form.value.url)
    ? "youtube"
    : telegramVideoUrl(form.value.url)
      ? "telegram"
      : "other",
);
let generation = 0,
  debounce: ReturnType<typeof setTimeout> | undefined,
  timer: ReturnType<typeof setInterval> | undefined;
async function load() {
  const current = ++generation;
  loading.value = true;
  try {
    const params = new URLSearchParams({
      q: query.value,
      source: source.value,
      status: status.value,
      page: String(page.value),
      page_size: "20",
    });
    const result = await api<FavoritePage>(`/favorites?${params}`);
    if (current === generation) {
      rows.value = result.items;
      total.value = result.total;
    }
  } finally {
    if (current === generation) loading.value = false;
  }
}
watch([query, source, status], () => {
  page.value = 1;
  clearTimeout(debounce);
  debounce = setTimeout(() => act(load), 250);
});
watch(page, () => act(load));
onMounted(() => {
  void act(load);
  timer = setInterval(() => {
    if (!saving.value && !downloading.value) void act(load);
  }, 15000);
});
onUnmounted(() => {
  clearTimeout(debounce);
  clearInterval(timer);
  generation++;
});
function edit(row?: Favorite) {
  editId.value = row?.id || null;
  form.value = {
    url: row?.url || "",
    title: row?.title || "",
    note: row?.note || "",
  };
  editing.value = true;
}
async function save() {
  if (saving.value || !form.value.url.trim()) return;
  saving.value = true;
  try {
    await act(async () => {
      if (editId.value)
        await api(`/favorites/${editId.value}`, {
          method: "PUT",
          body: JSON.stringify({
            title: form.value.title,
            note: form.value.note,
          }),
        });
      else await post<Favorite>("/favorites", form.value);
      editing.value = false;
      ElMessage.success(
        editId.value ? "收藏已更新" : "已收藏，相同视频链接会自动去重",
      );
      await load();
    });
  } finally {
    saving.value = false;
  }
}
async function fetchTitle() {
  if (fetching.value || formSource.value === "other") return;
  fetching.value = true;
  const url = form.value.url;
  try {
    await act(async () => {
      const result = await post<{ original: string }>(
        `/${formSource.value}/title-preview`,
        { url, optimize: false },
      );
      if (form.value.url === url)
        form.value.title = result.original.slice(0, 200);
    });
  } finally {
    fetching.value = false;
  }
}
async function remove(row: Favorite) {
  if (
    !(await confirm(
      "取消收藏此链接？已下载素材、任务和成功记录都会保留。",
      "取消收藏",
    ))
  )
    return;
  await act(async () => {
    await api(`/favorites/${row.id}`, { method: "DELETE" });
    await load();
  });
}
async function showHistory(row: Favorite) {
  await act(async () => {
    historyTasks.value = await api<Task[]>(`/favorites/${row.id}/history`);
    history.value = row;
  });
}
async function watchVideo(row: Favorite) {
  if (row.material_id) {
    const material = await act(() =>
      api<Material>(`/materials/${row.material_id}`),
    );
    if (material) {
      previewMaterial.value = material;
      return;
    }
  }
  preview.value = row;
}
async function download(row: Favorite) {
  if (downloading.value || row.source === "other") return;
  if (
    row.downloaded_at &&
    !(await confirm(
      "该视频曾下载过，是否重新下载？也可直接预览或使用已有素材发布。",
      "重新下载",
    ))
  )
    return;
  downloading.value = row.id;
  try {
    await act(async () => {
      const cache = `sau-favorite-download-${row.id}`;
      const key = localStorage.getItem(cache) || crypto.randomUUID();
      localStorage.setItem(cache, key);
      const result = await post<{ id: string }>(`/${row.source}/downloads`, {
        url: row.url,
        request_key: key,
        subtitles: false,
        preprocess: false,
      });
      localStorage.removeItem(cache);
      drawerTask.value = result.id;
      await Promise.all([load(), refresh()]);
    });
  } finally {
    downloading.value = 0;
  }
}
async function publish(row: Favorite, useMaterial = false) {
  if (row.publish_status === "unknown") {
    ElMessage.warning("该视频有发布结果待核实，请先查看记录并到平台确认");
    await showHistory(row);
    return;
  }
  if (
    row.published_at &&
    !(await confirm(
      "该视频已有成功发布记录，是否继续进入发布编辑？",
      "视频曾发布过",
    ))
  )
    return;
  if (useMaterial && row.material_id) {
    sessionStorage.setItem(
      "sau-publish-selection",
      JSON.stringify([row.material_id]),
    );
    await router.push("/publish");
  } else await router.push({ path: "/publish", query: { favorite: row.id } });
}
</script>

<template>
  <div class="page-heading">
    <div>
      <h1>视频收藏</h1>
      <p>先收藏，再观看、下载和发布；历史状态自动关联。</p>
    </div>
    <el-button type="primary" :icon="Plus" @click="edit()">收藏视频</el-button>
  </div>
  <section class="panel favorites-panel">
    <div class="favorites-filters">
      <el-input
        v-model="query"
        aria-label="搜索收藏"
        placeholder="搜索标题、链接或备注"
        clearable
      />
      <el-select v-model="source" aria-label="收藏来源" placeholder="全部来源"
        ><el-option label="全部来源" value="" /><el-option
          v-for="(name, key) in names"
          :key="key"
          :label="name"
          :value="key"
      /></el-select>
      <el-select v-model="status" aria-label="收藏状态"
        ><el-option label="全部状态" value="all" /><el-option
          label="尚未下载"
          value="not_downloaded" /><el-option
          label="尚未发布"
          value="not_published" /><el-option
          label="曾发布成功"
          value="published"
      /></el-select>
      <el-button :icon="Refresh" :loading="loading" @click="act(load)"
        >刷新</el-button
      >
    </div>
    <el-table
      :data="rows"
      height="100%"
      empty-text="暂无收藏，点击“收藏视频”添加链接"
      class="favorites-table"
    >
      <el-table-column label="收藏视频" min-width="280"
        ><template #default="{ row }">
          <div class="favorite-title">
            <el-icon><Star /></el-icon
            ><button class="text-link" @click="watchVideo(row)">
              {{ row.title || row.url }}
            </button>
          </div>
          <a
            class="favorite-url"
            :href="row.url"
            target="_blank"
            rel="noopener noreferrer"
            >{{ row.url }}</a
          >
          <p v-if="row.note" class="favorite-note" :title="row.note">
            {{ row.note }}
          </p>
        </template></el-table-column
      >
      <el-table-column label="来源" width="100"
        ><template #default="{ row }">{{
          names[row.source]
        }}</template></el-table-column
      >
      <el-table-column label="下载记录" width="155"
        ><template #default="{ row }">
          <el-tag :type="row.downloaded_at ? 'success' : 'info'" size="small">{{
            row.downloaded_at ? "下载过" : "未下载"
          }}</el-tag>
          <div v-if="row.download_status" class="small muted">
            任务：{{ statusLabels[row.download_status] }}
          </div>
          <span v-if="row.downloaded_at" class="small muted">{{
            date(row.downloaded_at)
          }}</span>
        </template></el-table-column
      >
      <el-table-column label="发布记录" width="165"
        ><template #default="{ row }">
          <el-tag
            :type="
              row.published_at
                ? 'success'
                : row.publish_status === 'unknown'
                  ? 'warning'
                  : 'info'
            "
            size="small"
            >{{
              row.published_at
                ? "发布过"
                : row.publish_status === "unknown"
                  ? "结果待核实"
                  : "未确认发布"
            }}</el-tag
          >
          <div v-if="row.publish_status" class="small muted">
            任务：{{ statusLabels[row.publish_status] }}
          </div>
          <span v-if="row.published_at" class="small muted">{{
            date(row.published_at)
          }}</span>
        </template></el-table-column
      >
      <el-table-column label="操作" width="300"
        ><template #default="{ row }">
          <div class="favorite-actions">
            <el-button link type="primary" @click="watchVideo(row)"
              >预览</el-button
            >
            <el-button
              link
              type="primary"
              :disabled="
                row.source === 'other' ||
                ['queued', 'running'].includes(row.download_status) ||
                !!downloading
              "
              @click="download(row)"
              >下载</el-button
            >
            <el-button
              link
              type="primary"
              :disabled="row.source === 'other'"
              @click="publish(row)"
              >下载发布</el-button
            >
            <el-button
              v-if="row.material_id"
              link
              type="primary"
              @click="publish(row, true)"
              >发布素材</el-button
            >
            <el-button link @click="showHistory(row)">记录</el-button>
            <el-button link @click="edit(row)">编辑</el-button>
            <el-button link type="danger" @click="remove(row)"
              >取消收藏</el-button
            >
          </div>
        </template></el-table-column
      >
    </el-table>
    <div class="pagination">
      <span class="muted small"
        >共 {{ total }} 个收藏 · 自动下载支持 YouTube、公开 Telegram 视频</span
      ><el-pagination
        v-model:current-page="page"
        :total="total"
        :page-size="20"
        layout="prev, pager, next"
      />
    </div>
  </section>
  <el-dialog
    v-model="editing"
    :title="editId ? '编辑收藏' : '收藏视频'"
    width="min(600px,94vw)"
    destroy-on-close
  >
    <el-form label-position="top" @submit.prevent="save">
      <el-form-item label="视频链接" required
        ><el-input
          v-model="form.url"
          aria-label="收藏视频链接"
          :disabled="!!editId"
          placeholder="粘贴 YouTube、Telegram 或其他视频网页链接"
          maxlength="2000"
      /></el-form-item>
      <el-form-item label="标题"
        ><div class="favorite-name-input">
          <el-input
            v-model="form.title"
            aria-label="收藏标题"
            placeholder="可手动填写，或读取原视频标题"
            maxlength="200"
          /><el-button
            :loading="fetching"
            :disabled="formSource === 'other' || !form.url || fetching"
            @click="fetchTitle"
            >读取标题</el-button
          >
        </div></el-form-item
      >
      <el-form-item label="备注"
        ><el-input
          v-model="form.note"
          aria-label="收藏备注"
          type="textarea"
          :rows="2"
          maxlength="2000"
      /></el-form-item>
    </el-form>
    <template #footer
      ><el-button @click="editing = false">取消</el-button
      ><el-button
        type="primary"
        :loading="saving"
        :disabled="!form.url.trim() || fetching"
        @click="save"
        >保存收藏</el-button
      ></template
    >
  </el-dialog>
  <el-dialog
    :model-value="!!preview"
    title="观看收藏视频"
    width="min(940px,94vw)"
    destroy-on-close
    @close="preview = null"
  >
    <template v-if="preview"
      ><iframe
        v-if="preview.embed_url"
        :src="preview.embed_url"
        :title="preview.title || '收藏视频播放器'"
        class="favorite-player"
        allow="fullscreen; encrypted-media; picture-in-picture"
        allowfullscreen
        referrerpolicy="strict-origin-when-cross-origin"
        sandbox="allow-scripts allow-same-origin allow-presentation allow-popups"
      />
      <p class="muted small">
        {{
          preview.embed_url
            ? "播放器由原平台提供；遇到地区、嵌入或登录限制，可打开原网页观看。"
            : "此网站暂不支持内嵌播放，请打开原网页观看。"
        }}
      </p>
      <a
        :href="preview.url"
        target="_blank"
        rel="noopener noreferrer"
        class="text-link"
        >打开原网页观看 ↗</a
      ></template
    >
  </el-dialog>
  <el-drawer
    :model-value="!!history"
    title="视频下载与发布记录"
    size="min(1000px,96vw)"
    append-to-body
    @close="history = null"
  >
    <template v-if="history"
      ><h3>{{ history.title || history.url }}</h3>
      <p class="muted small">
        {{ history.downloaded_at ? "已有下载成功记录" : "暂无下载成功记录" }} ·
        {{
          history.published_at
            ? "已有平台确认的发布记录"
            : "暂无平台确认的发布记录"
        }}。清理过的任务明细不再展示，成功标记保留。
      </p>
      <TaskTable :tasks="historyTasks"
    /></template>
  </el-drawer>
</template>

<style scoped>
.favorites-panel {
  overflow: hidden;
}
.favorites-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 10px;
}
.favorites-filters > .el-input {
  flex: 1;
  min-width: 180px;
}
.favorites-filters > .el-select {
  width: 140px;
}
.favorites-table {
  flex: 1;
  min-height: 0;
}
.favorite-title {
  display: flex;
  align-items: center;
  gap: 6px;
}
.favorite-title .el-icon {
  color: #d8a12d;
  flex: none;
}
.favorite-title button {
  text-align: left;
  overflow-wrap: anywhere;
}
.favorite-url,
.favorite-note {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #8693a6;
  font-size: 11px;
  margin: 3px 0 0;
}
.favorite-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
}
.favorite-actions .el-button {
  margin: 0;
}
.favorite-name-input {
  display: flex;
  gap: 8px;
  width: 100%;
}
.favorite-name-input > .el-input {
  flex: 1;
  min-width: 0;
}
.favorite-player {
  width: 100%;
  height: min(55vh, 520px);
  border: 0;
  background: #101828;
}
.pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
}
</style>
