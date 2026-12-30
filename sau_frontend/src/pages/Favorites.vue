<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { Plus, Refresh, Star, Delete } from "@element-plus/icons-vue";
import {
  api,
  post,
  type Favorite,
  type FavoritePage,
  type FavoriteTag,
  type FavoriteTitle,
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
import { withPublishedWarning } from "../published-warning";

const router = useRouter();
const rows = ref<Favorite[]>([]),
  total = ref(0),
  page = ref(1);
const query = ref(""),
  source = ref(""),
  status = ref("all");
const publication = ref("unpublished");
const loading = ref(false),
  saving = ref(false),
  fetching = ref(false),
  downloading = ref(0);
const marking = ref(0);
const editing = ref(false),
  editId = ref<number | null>(null);
const emptyForm = () => ({
  url: "",
  title: "",
  note: "",
  tag_ids: [] as number[],
  original_title: "",
  translated_title: "",
  title_warning: "",
});
const form = ref(emptyForm());
const tags = ref<FavoriteTag[]>([]),
  tagFilter = ref<number | "">("");
const managingTags = ref(false),
  tagBusy = ref(false),
  newTagName = ref("");
const tagEditId = ref<number | null>(null),
  tagEditName = ref("");
let titleRevision = 0,
  lastAutoTitle = "",
  titleTimer: ReturnType<typeof setTimeout> | undefined;
const preview = ref<Favorite | null>(null),
  history = ref<Favorite | null>(null);
const previewTask = ref<Task | null>(null),
  previewUrl = ref(""),
  previewError = ref("");
const previewBusy = ref(false);
let previewRevision = 0,
  previewTimer: ReturnType<typeof setTimeout> | undefined;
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
      publication: publication.value,
      page: String(page.value),
      page_size: "20",
    });
    if (tagFilter.value !== "") params.set("tag_id", String(tagFilter.value));
    const result = await api<FavoritePage>(`/favorites?${params}`);
    if (current === generation) {
      rows.value = result.items;
      total.value = result.total;
    }
  } finally {
    if (current === generation) loading.value = false;
  }
}
watch([query, source, status, tagFilter, publication], () => {
  page.value = 1;
  clearTimeout(debounce);
  debounce = setTimeout(() => act(load), 250);
});
watch(publication, () => act(loadTags));
watch(page, () => act(load));
onMounted(() => {
  void act(async () => {
    await Promise.all([load(), loadTags()]);
  });
  timer = setInterval(() => {
    if (!saving.value && !downloading.value)
      void act(async () => {
        await Promise.all([load(), loadTags()]);
      });
  }, 15000);
});
onUnmounted(() => {
  clearTimeout(debounce);
  clearInterval(timer);
  clearTimeout(previewTimer);
  previewRevision++;
  clearTimeout(titleTimer);
  titleRevision++;
  generation++;
});
function edit(row?: Favorite) {
  titleRevision++;
  clearTimeout(titleTimer);
  fetching.value = false;
  lastAutoTitle = "";
  editId.value = row?.id || null;
  form.value = {
    ...emptyForm(),
    url: row?.url || "",
    title: row?.title || "",
    note: row?.note || "",
    tag_ids: (row?.tags || []).map((tag) => tag.id),
    original_title: row?.original_title || "",
    translated_title: row?.translated_title || "",
    title_warning: row?.title_warning || "",
  };
  editing.value = true;
}
async function save() {
  if (saving.value || !form.value.url.trim()) return;
  // Saving is independent from title enrichment: a slow metadata/translation
  // request must not block a user who wants to bookmark the link immediately.
  titleRevision++;
  clearTimeout(titleTimer);
  fetching.value = false;
  saving.value = true;
  try {
    await act(async () => {
      let saved: Favorite | undefined;
      if (editId.value)
        saved = await api<Favorite>(`/favorites/${editId.value}`, {
          method: "PUT",
          body: JSON.stringify({
            title: form.value.title,
            note: form.value.note,
            tag_ids: [...form.value.tag_ids],
            original_title: form.value.original_title,
            translated_title: form.value.translated_title,
            title_warning: form.value.title_warning,
          }),
        });
      else {
        const body = {
          ...form.value,
          tag_ids: [...form.value.tag_ids],
          auto_fetch: false,
        };
        saved = await withPublishedWarning("收藏", (allow_published) =>
          post<Favorite>("/favorites", { ...body, allow_published }),
        );
      }
      if (!saved) return;
      if (!editId.value)
        publication.value = saved.published_at ? "published" : "unpublished";
      editing.value = false;
      ElMessage.success(
        editId.value
          ? "收藏已更新"
          : saved.published_at
            ? "已收藏至已发布列表"
            : "已收藏，相同视频链接会自动去重",
      );
      await Promise.all([load(), loadTags()]);
    });
  } finally {
    saving.value = false;
  }
}
async function fetchTitle() {
  if (formSource.value === "other" || !editing.value) return;
  clearTimeout(titleTimer);
  const revision = ++titleRevision;
  fetching.value = true;
  const url = form.value.url;
  const existingTitle = form.value.title;
  const replaceable = !existingTitle.trim() || existingTitle === lastAutoTitle;
  try {
    const result = await post<FavoriteTitle>("/favorites/title-preview", {
      url,
    });
    if (revision !== titleRevision || form.value.url !== url || !editing.value)
      return;
    if (result.original_title) {
      const sameOriginal = form.value.original_title === result.original_title;
      form.value.original_title = result.original_title;
      form.value.translated_title =
        result.translated_title ||
        (sameOriginal ? form.value.translated_title : "");
    }
    form.value.title_warning = result.title_warning;
    const title = (
      form.value.translated_title || form.value.original_title
    ).slice(0, 200);
    if (title && replaceable && form.value.title === existingTitle) {
      form.value.title = title;
      lastAutoTitle = title;
    }
  } catch (error) {
    if (revision === titleRevision && editing.value)
      form.value.title_warning = (error as Error).message;
  } finally {
    if (revision === titleRevision) fetching.value = false;
  }
}
watch(
  () => form.value.url,
  () => {
    if (editId.value || !editing.value) return;
    titleRevision++;
    clearTimeout(titleTimer);
    if (lastAutoTitle && form.value.title === lastAutoTitle)
      form.value.title = "";
    lastAutoTitle = "";
    form.value.original_title = "";
    form.value.translated_title = "";
    form.value.title_warning = "";
    fetching.value = formSource.value !== "other";
    if (fetching.value)
      titleTimer = setTimeout(() => {
        void fetchTitle();
      }, 650);
  },
);
watch(editing, (open) => {
  if (!open) {
    titleRevision++;
    clearTimeout(titleTimer);
    fetching.value = false;
  }
});
async function loadTags() {
  tags.value = await api<FavoriteTag[]>(
    `/favorite-tags?publication=${publication.value}`,
  );
  const ids = new Set(tags.value.map((tag) => tag.id));
  form.value.tag_ids = form.value.tag_ids.filter((id) => ids.has(id));
  if (
    tagFilter.value !== "" &&
    tagFilter.value !== 0 &&
    !ids.has(tagFilter.value)
  )
    tagFilter.value = "";
}
async function saveTag(tag?: FavoriteTag) {
  const name = (tag ? tagEditName.value : newTagName.value).trim();
  if (!name || tagBusy.value) return;
  tagBusy.value = true;
  try {
    await act(async () => {
      if (tag)
        await api(`/favorite-tags/${tag.id}`, {
          method: "PUT",
          body: JSON.stringify({ name }),
        });
      else await post("/favorite-tags", { name });
      newTagName.value = "";
      tagEditId.value = null;
      await Promise.all([loadTags(), load()]);
    });
  } finally {
    tagBusy.value = false;
  }
}
async function deleteTag(tag: FavoriteTag) {
  if (
    tagBusy.value ||
    !(await confirm(
      `删除标签“${tag.name}”？会取消与 ${tag.count} 个收藏的关联，收藏视频保留。`,
      "删除收藏标签",
    ))
  )
    return;
  tagBusy.value = true;
  try {
    await act(async () => {
      await api(`/favorite-tags/${tag.id}`, { method: "DELETE" });
      await Promise.all([loadTags(), load()]);
    });
  } finally {
    tagBusy.value = false;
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
  if (row.source === "youtube") void preparePreview(row);
}
function closePreview() {
  preview.value = null;
  previewTask.value = null;
  previewUrl.value = "";
  previewError.value = "";
  previewBusy.value = false;
  clearTimeout(previewTimer);
  previewRevision++;
}
async function preparePreview(row: Favorite, refresh = false) {
  const revision = ++previewRevision;
  clearTimeout(previewTimer);
  previewTask.value = null;
  previewUrl.value = "";
  previewError.value = "";
  previewBusy.value = true;
  try {
    const result = await post<{ id: string }>(`/favorites/${row.id}/preview`, {
      refresh,
    });
    const poll = async () => {
      if (revision !== previewRevision || !preview.value) return;
      try {
        const task = await api<Task>(`/tasks/${result.id}`);
        if (revision !== previewRevision || !preview.value) return;
        previewTask.value = task;
        if (task.status === "succeeded") {
          previewUrl.value = `/api/v2/favorite-previews/${task.id}/video`;
          previewBusy.value = false;
        } else if (
          ["failed", "cancelled", "interrupted", "unknown"].includes(
            task.status,
          )
        ) {
          previewError.value =
            task.error || "预览未能准备完成，请重试或打开原网页观看";
          previewBusy.value = false;
        } else
          previewTimer = setTimeout(() => {
            void poll();
          }, 1000);
      } catch (error) {
        if (revision === previewRevision) {
          previewError.value = (error as Error).message;
          previewBusy.value = false;
        }
      }
    };
    await poll();
  } catch (error) {
    if (revision === previewRevision) {
      previewError.value = (error as Error).message;
      previewBusy.value = false;
    }
  }
}
async function download(row: Favorite) {
  if (downloading.value || row.source === "other") return;
  if (
    row.downloaded_at &&
    !row.published_at &&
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
      const body = {
        url: row.url,
        request_key: key,
        subtitles: false,
        preprocess: false,
      };
      const result = await withPublishedWarning("下载", (allow_published) =>
        post<{ id: string }>(`/${row.source}/downloads`, {
          ...body,
          allow_published,
        }),
      );
      if (!result) return;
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
      "该视频已有发布记录，是否继续进入发布编辑？",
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
async function markPublished(row: Favorite, published: boolean) {
  if (marking.value) return;
  marking.value = row.id;
  try {
    if (
      !(await confirm(
        published
          ? "确认这个视频已通过手机等方式发布？标记后会移入“已发布”列表，也可以撤销。"
          : "撤销这个视频的手动发布标记？平台已确认的发布记录会保留。",
        published ? "手动标记已发布" : "撤销手动标记",
      ))
    )
      return;
    await act(async () => {
      const saved = await api<Favorite>(`/favorites/${row.id}/publication`, {
        method: "PUT",
        body: JSON.stringify({ published }),
      });
      ElMessage.success(
        published
          ? "已手动标记，可在“已发布”列表查看"
          : saved.platform_published_at
            ? "手动标记已撤销，平台发布记录已保留"
            : "已撤销手动标记，视频已回到“未发布”列表",
      );
      await Promise.all([load(), loadTags()]);
    });
  } finally {
    marking.value = 0;
  }
}
function rowCommand(command: string, row: Favorite) {
  if (command === "download") return download(row);
  if (command === "material") return publish(row, true);
  if (command === "history") return showHistory(row);
  if (command === "edit") return edit(row);
  if (command === "mark") return markPublished(row, !row.published_at);
  if (command === "remove") return remove(row);
}
</script>

<template>
  <div class="page-heading">
    <div>
      <h1>视频收藏</h1>
      <p>先收藏，再观看、下载和发布；历史状态自动关联。</p>
    </div>
    <div class="favorites-heading-actions">
      <el-button @click="managingTags = true">标签管理</el-button>
      <el-button type="primary" :icon="Plus" @click="edit()"
        >收藏视频</el-button
      >
    </div>
  </div>
  <div class="page-tabs" role="tablist" aria-label="收藏发布状态">
    <button
      role="tab"
      :aria-selected="publication === 'unpublished'"
      :class="{ active: publication === 'unpublished' }"
      @click="publication = 'unpublished'"
    >
      未发布
    </button>
    <button
      role="tab"
      :aria-selected="publication === 'published'"
      :class="{ active: publication === 'published' }"
      @click="publication = 'published'"
    >
      已发布
    </button>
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
          value="not_downloaded"
      /></el-select>
      <el-button :icon="Refresh" :loading="loading" @click="act(load)"
        >刷新</el-button
      >
    </div>
    <div class="favorites-tag-tabs" role="tablist" aria-label="收藏标签">
      <button
        role="tab"
        :aria-selected="tagFilter === ''"
        :class="{ active: tagFilter === '' }"
        @click="tagFilter = ''"
      >
        全部
      </button>
      <button
        role="tab"
        :aria-selected="tagFilter === 0"
        :class="{ active: tagFilter === 0 }"
        @click="tagFilter = 0"
      >
        未添加标签
      </button>
      <button
        v-for="tag in tags"
        :key="tag.id"
        role="tab"
        :aria-selected="tagFilter === tag.id"
        :class="{ active: tagFilter === tag.id }"
        @click="tagFilter = tag.id"
      >
        {{ tag.name }} ({{ tag.count }})
      </button>
    </div>
    <el-table
      :data="rows"
      height="100%"
      :empty-text="
        publication === 'published'
          ? '暂无已发布的收藏视频'
          : '暂无未发布收藏，点击“收藏视频”添加链接'
      "
      class="favorites-table"
    >
      <el-table-column label="收藏视频" min-width="300"
        ><template #default="{ row }">
          <div class="favorite-line">
            <el-icon class="favorite-star"><Star /></el-icon
            ><button
              class="text-link ellipsis favorite-name"
              :title="row.title || row.url"
              @click="watchVideo(row)"
            >
              {{ row.title || row.url }}
            </button>
            <el-tag v-for="tag in row.tags" :key="tag.id" size="small">{{
              tag.name
            }}</el-tag>
            <el-tag
              v-if="row.title_warning"
              type="warning"
              size="small"
              :title="row.title_warning"
              >标题提示</el-tag
            >
            <span
              v-if="row.note"
              class="muted small ellipsis favorite-inline-note"
              :title="row.note"
              >{{ row.note }}</span
            >
          </div>
        </template></el-table-column
      >
      <el-table-column label="来源" width="88"
        ><template #default="{ row }"
          ><span class="cell-meta">{{ names[row.source] }}</span></template
        ></el-table-column
      >
      <el-table-column label="收藏时间" prop="created_at" width="152">
        <template #default="{ row }">
          <time class="cell-meta" :datetime="row.created_at">{{ date(row.created_at, true) }}</time>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="248"
        ><template #default="{ row }">
          <div class="favorite-state">
            <el-tag
              :type="row.downloaded_at ? 'success' : 'info'"
              size="small"
              :title="
                row.downloaded_at ? '下载于 ' + date(row.downloaded_at) : ''
              "
              >{{ row.downloaded_at ? "下载过" : "未下载" }}</el-tag
            >
            <el-tag
              :type="
                row.published_at
                  ? 'success'
                  : row.publish_status === 'unknown'
                    ? 'warning'
                    : 'info'
              "
              size="small"
              :title="
                row.published_at ? '发布于 ' + date(row.published_at) : ''
              "
              >{{
                row.published_at
                  ? row.manual_published_at && !row.platform_published_at
                    ? "手动已发布"
                    : "发布过"
                  : row.publish_status === "unknown"
                    ? "结果待核实"
                    : "未确认发布"
              }}</el-tag
            >
            <span
              v-if="
                row.download_status &&
                ['queued', 'running'].includes(row.download_status)
              "
              class="favorite-task"
              >下载{{ statusLabels[row.download_status] }}</span
            >
            <span
              v-if="
                row.publish_status &&
                ['queued', 'running'].includes(row.publish_status)
              "
              class="favorite-task"
              >发布{{ statusLabels[row.publish_status] }}</span
            >
            <el-button
              v-if="!row.published_at"
              link
              type="success"
              size="small"
              :disabled="!!marking"
              @click="markPublished(row, true)"
              >标记已发布</el-button
            >
            <el-button
              v-else-if="row.manual_published_at"
              link
              size="small"
              :disabled="!!marking"
              @click="markPublished(row, false)"
              >撤销标记</el-button
            >
          </div>
        </template></el-table-column
      >
      <el-table-column label="操作" width="212" fixed="right"
        ><template #default="{ row }">
          <div class="row-actions favorite-actions">
            <el-button link type="primary" @click="watchVideo(row)"
              >预览</el-button
            >
            <el-button
              link
              type="primary"
              :disabled="row.source === 'other'"
              @click="publish(row)"
              >下载发布</el-button
            >
            <el-dropdown
              trigger="click"
              @command="(command: string) => rowCommand(command, row)"
              ><el-button link>更多</el-button
              ><template #dropdown
                ><el-dropdown-menu
                  ><el-dropdown-item
                    command="download"
                    :disabled="
                      row.source === 'other' ||
                      ['queued', 'running'].includes(row.download_status) ||
                      !!downloading
                    "
                    >仅下载素材</el-dropdown-item
                  ><el-dropdown-item v-if="row.material_id" command="material"
                    >发布已有素材</el-dropdown-item
                  ><el-dropdown-item command="history"
                    >查看记录</el-dropdown-item
                  ><el-dropdown-item command="edit"
                    >编辑标题标签</el-dropdown-item
                  ><el-dropdown-item command="mark" :disabled="!!marking">{{
                    row.published_at ? "撤销手动标记" : "手动标记已发布"
                  }}</el-dropdown-item
                  ><el-dropdown-item command="remove" divided
                    >取消收藏</el-dropdown-item
                  ></el-dropdown-menu
                ></template
              ></el-dropdown
            ><button
              class="icon-button row-delete"
              title="取消收藏"
              aria-label="取消收藏"
              @click="remove(row)"
            >
              <el-icon><Delete /></el-icon>
            </button>
          </div> </template
      ></el-table-column>
    </el-table>
    <div class="pagination">
      <span class="muted small"
        >共 {{ total }} 个收藏 · 自动下载支持 YouTube、公开 Telegram 视频</span
      ><el-pagination
        v-model:current-page="page"
        :total="total"
        :page-size="20"
        layout="prev, pager, next"
        small
        background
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
      <p v-if="fetching" class="muted small" role="status">
        正在自动读取标题并翻译，可直接保存，也可以继续填写标题、标签和备注…
      </p>
      <p v-if="form.title_warning" class="title-warning small" role="status">
        {{ form.title_warning
        }}<router-link to="/settings">翻译设置</router-link>
      </p>
      <el-form-item label="标题"
        ><div class="favorite-name-input">
          <el-input
            v-model="form.title"
            aria-label="收藏标题"
            placeholder="自动读取并优先填入中文译文，也可手动修改"
            maxlength="200"
          /><el-button
            :loading="fetching"
            :disabled="formSource === 'other' || !form.url || fetching"
            @click="fetchTitle"
            >重新读取并翻译</el-button
          >
        </div></el-form-item
      >
      <details
        v-if="form.original_title || form.translated_title"
        class="favorite-original"
      >
        <summary>原标题与中文译文</summary>
        <p v-if="form.original_title">
          原标题：{{ form.original_title }}
          <el-button
            link
            type="primary"
            @click="form.title = form.original_title.slice(0, 200)"
            >使用原标题</el-button
          >
        </p>
        <p v-if="form.translated_title">
          中文译文：{{ form.translated_title }}
          <el-button
            link
            type="primary"
            @click="form.title = form.translated_title.slice(0, 200)"
            >使用中文译文</el-button
          >
        </p>
      </details>
      <el-form-item label="标签">
        <div class="favorite-name-input">
          <el-select
            v-model="form.tag_ids"
            multiple
            filterable
            aria-label="收藏标签"
            placeholder="选择收藏标签，可选多个"
          >
            <el-option
              v-for="tag in tags"
              :key="tag.id"
              :value="tag.id"
              :label="tag.name"
            /> </el-select
          ><el-button @click="managingTags = true">管理标签</el-button>
        </div>
      </el-form-item>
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
        :disabled="!form.url.trim()"
        @click="save"
        >保存收藏</el-button
      ></template
    >
  </el-dialog>
  <el-dialog
    v-model="managingTags"
    title="收藏标签管理"
    width="min(600px,94vw)"
    append-to-body
  >
    <div class="favorite-name-input">
      <el-input
        v-model="newTagName"
        aria-label="新标签名称"
        placeholder="输入新标签名称"
        maxlength="30"
        @keyup.enter="saveTag()"
      />
      <el-button
        type="primary"
        :loading="tagBusy"
        :disabled="!newTagName.trim()"
        @click="saveTag()"
        >新增标签</el-button
      >
    </div>
    <el-table :data="tags" max-height="400" empty-text="暂无标签，请先新增">
      <el-table-column label="标签名称" min-width="160"
        ><template #default="{ row }"
          ><el-input
            v-if="tagEditId === row.id"
            v-model="tagEditName"
            aria-label="修改标签名称"
            maxlength="30"
            @keyup.enter="saveTag(row)"
          /><span v-else>{{ row.name }}</span></template
        ></el-table-column
      >
      <el-table-column label="收藏数" width="80" prop="count" />
      <el-table-column label="操作" width="160"
        ><template #default="{ row }">
          <template v-if="tagEditId === row.id"
            ><el-button
              link
              type="primary"
              :disabled="tagBusy || !tagEditName.trim()"
              @click="saveTag(row)"
              >保存</el-button
            ><el-button link @click="tagEditId = null"
              >取消</el-button
            ></template
          >
          <template v-else
            ><el-button
              link
              :disabled="tagBusy"
              @click="
                tagEditId = row.id;
                tagEditName = row.name;
              "
              >重命名</el-button
            ><el-button
              link
              type="danger"
              :disabled="tagBusy"
              @click="deleteTag(row)"
              >删除</el-button
            ></template
          >
        </template></el-table-column
      >
    </el-table>
    <template #footer
      ><el-button @click="managingTags = false">完成</el-button></template
    >
  </el-dialog>
  <el-dialog
    :model-value="!!preview"
    title="观看收藏视频"
    width="min(940px,94vw)"
    destroy-on-close
    @close="closePreview"
  >
    <template v-if="preview"
      ><template v-if="preview.source === 'youtube'">
        <video
          v-if="previewUrl"
          :key="previewUrl"
          :src="previewUrl"
          controls
          autoplay
          playsinline
          class="favorite-player"
          @error="
            previewError =
              '本机预览暂时无法播放，请重新准备预览或打开原网页观看'
          "
        />
        <div v-else class="favorite-preview-status" aria-live="polite">
          <p>
            {{
              previewBusy
                ? previewTask?.phase || "正在准备预览…"
                : "预览尚未就绪"
            }}
          </p>
          <el-progress
            v-if="previewBusy && previewTask?.progress != null"
            :percentage="previewTask.progress"
          />
        </div>
        <p v-if="previewError" class="danger-text small">{{ previewError }}</p>
        <div class="favorite-preview-actions">
          <span class="muted small"
            >使用已导入的 YouTube 登录凭据和下载代理准备本机预览。</span
          >
          <el-button
            size="small"
            :disabled="previewBusy"
            @click="preparePreview(preview!, true)"
            >重新准备预览</el-button
          >
          <el-button
            v-if="previewTask && previewBusy"
            size="small"
            @click="drawerTask = previewTask.id"
            >查看准备任务</el-button
          >
          <router-link v-if="previewError" to="/settings" @click="closePreview"
            >更新登录凭据</router-link
          >
        </div>
      </template>
      <iframe
        v-else-if="preview.embed_url"
        :src="preview.embed_url"
        :title="preview.title || '收藏视频播放器'"
        class="favorite-player"
        allow="fullscreen; encrypted-media; picture-in-picture"
        allowfullscreen
        referrerpolicy="strict-origin-when-cross-origin"
        sandbox="allow-scripts allow-same-origin allow-presentation allow-popups"
      />
      <p v-if="preview.source !== 'youtube'" class="muted small">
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
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
}
.favorites-filters > .el-input {
  flex: 1;
  min-width: 180px;
}
.favorites-filters > .el-select {
  width: 132px;
}
.favorites-tag-tabs {
  display: flex;
  gap: 4px;
  overflow-x: auto;
  padding: 0 var(--space-3);
  border-top: 1px solid var(--line-2);
  border-bottom: 1px solid var(--line-1);
  background: var(--surface-2);
  scrollbar-width: thin;
}
.favorites-tag-tabs button {
  flex: none;
  padding: 10px 12px 9px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--text-3);
  cursor: pointer;
  font-size: var(--fs-1);
  white-space: nowrap;
}
.favorites-tag-tabs button:hover {
  color: var(--brand);
}
.favorites-tag-tabs button.active {
  border-bottom-color: var(--brand);
  color: var(--brand);
  font-weight: 600;
}
.favorites-table {
  flex: 1;
  min-height: 0;
}
.favorite-line {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}
.favorite-star {
  color: #b8860b;
  flex: none;
  font-size: 14px;
}
.favorite-name {
  min-width: 0;
  flex: 0 1 auto;
  font-size: var(--fs-2);
}
.favorite-inline-note {
  flex: 0 1 auto;
  max-width: 30%;
}
.favorite-state {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  min-width: 0;
}
.favorite-state .el-tag {
  flex: none;
}
.favorite-task {
  color: var(--brand);
  font-size: var(--fs-1);
  white-space: nowrap;
}
.favorite-actions {
  flex-wrap: nowrap;
  gap: var(--space-2);
}
.favorite-actions .el-button {
  margin: 0;
}
.favorite-name-input {
  display: flex;
  gap: var(--space-2);
  width: 100%;
}
.favorite-name-input > .el-input {
  flex: 1;
  min-width: 0;
}
.favorite-name-input > .el-select {
  flex: 1;
  min-width: 0;
}
.favorites-heading-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
.favorites-heading-actions .el-button + .el-button {
  margin-left: 0;
}
.favorite-original {
  margin: 0 0 var(--space-3);
  padding: var(--space-2);
  background: var(--surface-2);
  border-radius: var(--radius-sm);
  font-size: var(--fs-1);
}
.favorite-original summary {
  cursor: pointer;
  color: var(--text-3);
}
.favorite-original p {
  margin: 6px 0;
  overflow-wrap: anywhere;
}
.favorite-player {
  width: 100%;
  height: min(55vh, 520px);
  border: 0;
  background: #101828;
}
.favorite-preview-status {
  display: grid;
  place-content: center;
  min-height: 240px;
  background: var(--surface-2);
  border-radius: var(--radius-md);
}
.favorite-preview-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin: var(--space-2) 0;
}
.favorite-preview-actions .el-button {
  margin: 0;
}
</style>
