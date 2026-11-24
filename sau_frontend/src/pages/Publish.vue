<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Plus,
  VideoPlay,
  Promotion,
  ArrowRight,
  Delete,
  Select,
  Edit,
  Upload,
} from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import {
  api,
  media,
  post,
  upload,
  type Batch,
  type Material,
  type PublishItem,
} from "../api";
import {
  act,
  confirm,
  drawerTask,
  platformLetters,
  platformNames,
  previewMaterial,
  refresh,
  state,
  titleOf,
} from "../state";
import { emptyDraft, fillItems, restoreDraft } from "../draft";
import MaterialBrowser from "../components/MaterialBrowser.vue";
import TaskTable from "../components/TaskTable.vue";
import ProcessingOptions from "../components/ProcessingOptions.vue";
import MusicEditor from "../components/MusicEditor.vue";
import type { AudioEdit } from "../audio-edit";
import { restoreYouTubeDraft, youtubeVideoUrl } from "../youtube-publish";
import { telegramVideoUrl } from "../telegram-publish";

const draft = ref(restoreDraft(localStorage.getItem("sau-publish-draft-v2")));
const savedSource = localStorage.getItem("sau-publish-source-mode");
const sourceMode = ref<"local" | "youtube" | "telegram">(
  savedSource === "youtube" || savedSource === "telegram"
    ? savedSource
    : "local",
);
const youtubeDraft = ref(
  restoreYouTubeDraft(localStorage.getItem("sau-youtube-publish-draft")),
);
const telegramDraft = ref(
  restoreYouTubeDraft(localStorage.getItem("sau-telegram-publish-draft")),
);
telegramDraft.value.subtitles = false;
const linkDraft = computed({
  get: () =>
    sourceMode.value === "telegram" ? telegramDraft.value : youtubeDraft.value,
  set: (value) => {
    if (sourceMode.value === "telegram") telegramDraft.value = value;
    else youtubeDraft.value = value;
  },
});
const linkName = computed(() =>
  sourceMode.value === "telegram" ? "Telegram" : "YouTube",
);
const validLinkUrl = computed(() =>
  (sourceMode.value === "telegram" ? telegramVideoUrl : youtubeVideoUrl)(
    linkDraft.value.url,
  ),
);
const titleBusy = ref("");
const originalTitle = ref("");
const translatedTitle = ref("");
const recommendations = ref<string[]>([]);
const recommendationsCollapsed = ref(false);
const titleWarning = ref("");
const processingDialog = ref(false);
const processingConfig = ref<Record<string, any>>({});
const savedProcessingConfig = ref<Record<string, any>>({});
watch(
  processingConfig,
  (value) => {
    localStorage.setItem(
      "sau-youtube-processing-config",
      JSON.stringify(value),
    );
  },
  { deep: true },
);
const videoCount = computed(() =>
  sourceMode.value !== "local"
    ? Number(!!validLinkUrl.value)
    : materials.value.length,
);
let titleGeneration = 0;
for (const [value, key] of [
  [youtubeDraft, "sau-youtube-publish-draft"],
  [telegramDraft, "sau-telegram-publish-draft"],
] as const) {
  watch(
    value,
    (draft) =>
      localStorage.setItem(
        key,
        JSON.stringify({ ...draft, subtitlePreferenceVersion: 1 }),
      ),
    { deep: true },
  );
}
watch(
  () => linkDraft.value.url,
  () => {
    titleGeneration++;
    originalTitle.value = "";
    translatedTitle.value = "";
    recommendations.value = [];
    titleWarning.value = "";
  },
);
const materials = ref<Material[]>([]);
const fileInput = ref<HTMLInputElement>();
const importing = ref(false);
const importPercent = ref(0);
const picker = ref(false);
const picked = ref<Material[]>([]);
const current = ref<number | null>(null);
watch([sourceMode, current], () => {
  localStorage.setItem("sau-publish-source-mode", sourceMode.value);
  previewFailed.value = false;
  titleGeneration++;
  recommendations.value = [];
  titleWarning.value = "";
  translatedTitle.value = "";
});
const route = useRoute();
if (route.query.source === "youtube" || route.query.source === "telegram")
  sourceMode.value = route.query.source;
const router = useRouter();
const activeTab = computed({
  get: () => (route.query.tab === "history" ? "history" : "compose"),
  set: (tab: string) => {
    router.replace({
      query: { ...route.query, tab: tab === "history" ? "history" : undefined },
    });
  },
});
const platform = ref(0);
const busy = ref(false);
const initializing = ref(true);
const bulkDialog = ref(false);
const bulkTitle = ref(""),
  bulkDescription = ref(""),
  bulkTags = ref("");
const fillTitle = ref(false),
  fillDescription = ref(true),
  fillTags = ref(true);
const previewFailed = ref(false);
const currentMaterial = computed(() =>
  sourceMode.value === "local"
    ? materials.value.find((m) => m.id === current.value)
    : undefined,
);
const currentItem = computed(() =>
  sourceMode.value !== "local"
    ? linkDraft.value
    : draft.value.items.find((m) => m.material_id === current.value),
);
const accounts = computed(() =>
  state.accounts.filter((a) => !platform.value || a.type === platform.value),
);
const selectedAccounts = computed(() =>
  state.accounts.filter((a) => draft.value.account_ids.includes(a.id)),
);
const allAvailableSelected = computed(() => {
  const valid = accounts.value.filter((a) => a.status === 1);
  return (
    valid.length > 0 &&
    valid.every((a) => draft.value.account_ids.includes(a.id))
  );
});
const publishTasks = computed(() =>
  state.tasks.filter(
    (t) =>
      t.kind === "publish" ||
      (["download", "processing"].includes(t.kind) &&
        Array.isArray(t.payload.publish_jobs) &&
        t.payload.publish_jobs.length > 0),
  ),
);
const expected = computed(
  () => videoCount.value * selectedAccounts.value.length,
);
const canSubmit = computed(
  () =>
    !initializing.value &&
    !importing.value &&
    expected.value > 0 &&
    (sourceMode.value !== "local"
      ? !!validLinkUrl.value && !!linkDraft.value.title.trim()
      : draft.value.items.every((i) => i.title.trim())) &&
    !titleBusy.value &&
    selectedAccounts.value.every((a) => a.status === 1),
);
const onlyTencent = computed(
  () =>
    selectedAccounts.value.length > 0 &&
    selectedAccounts.value.every((a) => a.type === 2),
);
const includesTencent = computed(() =>
  selectedAccounts.value.some((a) => a.type === 2),
);
const templateOptions = ref<Record<string, string[]>>({});
const selectionTemplate = ref("");
let previousContent = JSON.stringify([
  draft.value.items,
  draft.value.account_ids,
]);

watch(
  draft,
  (value) => {
    const content = JSON.stringify([value.items, value.account_ids]);
    if (content !== previousContent) {
      previousContent = content;
      value.request_key = crypto.randomUUID();
    }
    if (!initializing.value) {
      localStorage.setItem("sau-publish-draft-v2", JSON.stringify(value));
    }
  },
  { deep: true },
);
watch(current, () => (previewFailed.value = false));
onMounted(async () => {
  await act(async () => {
    if (!state.loaded) await refresh();
    draft.value.account_ids = draft.value.account_ids.filter((id) =>
      state.accounts.some((a) => a.id === id),
    );
    const fromLibrary = JSON.parse(
      sessionStorage.getItem("sau-publish-selection") || "[]",
    ) as number[];
    sessionStorage.removeItem("sau-publish-selection");
    if (fromLibrary.length) sourceMode.value = "local";
    const ids = [
      ...new Set([
        ...draft.value.items.map((i) => i.material_id),
        ...fromLibrary,
      ]),
    ];
    const results = await Promise.all(
      ids.map((id) => api<Material>(`/materials/${id}`).catch(() => null)),
    );
    materials.value = results.filter((m): m is Material => m !== null);
    const available = new Set(materials.value.map((m) => m.id));
    draft.value.items = draft.value.items.filter((i) =>
      available.has(i.material_id),
    );
    materials.value.forEach((m) => {
      if (!draft.value.items.some((i) => i.material_id === m.id))
        draft.value.items.push(makeItem(m));
    });
    if (results.some((r) => !r))
      ElMessage.warning("部分草稿素材已不存在，已从列表中移除");
    current.value = materials.value[0]?.id || null;
    const settings = await api<{
      publishTopicPresets: Record<string, string[]>;
      videoProcessing: Record<string, any>;
    }>("/settings");
    templateOptions.value = settings.publishTopicPresets;
    savedProcessingConfig.value = { ...settings.videoProcessing };
    try {
      const saved = JSON.parse(
        localStorage.getItem("sau-youtube-processing-config") || "null",
      );
      processingConfig.value =
        saved && typeof saved === "object" && !Array.isArray(saved)
          ? { ...settings.videoProcessing, ...saved }
          : { ...settings.videoProcessing };
    } catch {
      processingConfig.value = { ...settings.videoProcessing };
    }
  });
  initializing.value = false;
});

function makeItem(m: Material): PublishItem {
  return {
    material_id: m.id,
    title: titleOf(m),
    description: m.video_description || "",
    tags: [],
  };
}
async function importVideos(files: File[]) {
  if (!files.length || importing.value || initializing.value || busy.value)
    return;
  importing.value = true;
  importPercent.value = 0;
  try {
    await act(async () => {
      const rows = await upload(
        files,
        (value) => (importPercent.value = value),
      );
      for (const row of rows) {
        if (!materials.value.some((m) => m.id === row.id))
          materials.value.push(row);
        if (!draft.value.items.some((item) => item.material_id === row.id))
          draft.value.items.push(makeItem(row));
      }
      if (rows[0]) current.value = rows[0].id;
      ElMessage.success(`已上传 ${rows.length} 条视频并加入本次发布`);
      await refresh();
    });
  } finally {
    importing.value = false;
    if (fileInput.value) fileInput.value.value = "";
  }
}
function openPicker() {
  picked.value = [...materials.value];
  picker.value = true;
}
function applySelection() {
  const existing = new Map(draft.value.items.map((i) => [i.material_id, i]));
  materials.value = [...picked.value];
  draft.value.items = picked.value.map(
    (m) => existing.get(m.id) || makeItem(m),
  );
  if (!materials.value.some((m) => m.id === current.value))
    current.value = materials.value[0]?.id || null;
  picker.value = false;
}
function remove(id: number) {
  materials.value = materials.value.filter((m) => m.id !== id);
  draft.value.items = draft.value.items.filter((i) => i.material_id !== id);
  if (current.value === id) current.value = materials.value[0]?.id || null;
}
function selectAccounts() {
  const valid = accounts.value.filter((a) => a.status === 1).map((a) => a.id);
  const allSelected = valid.every((id) => draft.value.account_ids.includes(id));
  draft.value.account_ids = allSelected
    ? draft.value.account_ids.filter((id) => !valid.includes(id))
    : [...new Set([...draft.value.account_ids, ...valid])];
}
function toggleAccount(id: number, valid: boolean) {
  if (!valid) return;
  draft.value.account_ids = draft.value.account_ids.includes(id)
    ? draft.value.account_ids.filter((value) => value !== id)
    : [...draft.value.account_ids, id];
}
function bulkFill() {
  const values: Partial<PublishItem> = {};
  if (fillTitle.value) values.title = bulkTitle.value;
  if (fillDescription.value) values.description = bulkDescription.value;
  if (fillTags.value)
    values.tags = bulkTags.value
      .split(/[,，\n]/)
      .map((t) => t.trim().replace(/^#/, ""))
      .filter(Boolean);
  draft.value.items = fillItems(draft.value.items, values);
  bulkDialog.value = false;
  ElMessage.success("已填充到所有选中素材，您仍可逐条修改");
}
async function submit() {
  if (!canSubmit.value || busy.value) return;
  if (
    !(await confirm(
      sourceMode.value !== "local"
        ? `下载这条 ${linkName.value} 视频${linkDraft.value.preprocess ? "并完成预处理后" : "后"}，发布到 ${selectedAccounts.value.length} 个账号。请确认标题和账号无误。`
        : `即将将 ${draft.value.items.length} 条视频发布到 ${selectedAccounts.value.length} 个账号，共 ${expected.value} 条发布任务。请确认文案和账号无误。`,
      "确认立即发布",
    ))
  )
    return;
  busy.value = true;
  await act(async () => {
    if (sourceMode.value !== "local") {
      const body = {
        ...linkDraft.value,
        url: validLinkUrl.value,
        subtitles:
          sourceMode.value === "telegram" ? false : linkDraft.value.subtitles,
        account_ids: draft.value.account_ids,
        processing_config: linkDraft.value.preprocess
          ? processingConfig.value
          : undefined,
      };
      const content = JSON.stringify(body);
      let requestKey = crypto.randomUUID();
      try {
        const previous = JSON.parse(
          localStorage.getItem("sau-youtube-submission") || "null",
        );
        if (previous?.content === content && typeof previous.key === "string")
          requestKey = previous.key;
      } catch {
        /* A damaged cache starts a fresh submission. */
      }
      localStorage.setItem(
        "sau-youtube-submission",
        JSON.stringify({ key: requestKey, content }),
      );
      const result = await post<{ id: string }>(
        `/${sourceMode.value}/downloads`,
        {
          ...body,
          request_key: requestKey,
        },
      );
      localStorage.removeItem("sau-youtube-submission");
      ElMessage.success("已提交，下载完成后按所选流程自动发布");
      linkDraft.value = restoreYouTubeDraft(null);
      drawerTask.value = result.id;
      activeTab.value = "history";
      await refresh();
      return;
    }
    const batch = await post<Batch>("/publish-batches", draft.value);
    ElMessage.success(`已提交 ${batch.tasks.length} 条发布任务`);
    draft.value = emptyDraft();
    materials.value = [];
    current.value = null;
    localStorage.removeItem("sau-publish-draft-v2");
    activeTab.value = "history";
    await refresh();
  });
  busy.value = false;
}

async function fetchYoutubeTitle() {
  if (!validLinkUrl.value || titleBusy.value) return;
  const generation = ++titleGeneration;
  const existingTitle = linkDraft.value.title;
  titleBusy.value = "fetch";
  titleWarning.value = "";
  await act(async () => {
    const result = await post<{
      original: string;
      translated: string;
      recommendations: string[];
      warning: string;
    }>(`/${sourceMode.value}/title-preview`, { url: validLinkUrl.value });
    if (generation !== titleGeneration) return;
    originalTitle.value = result.original;
    translatedTitle.value = result.translated;
    recommendations.value = result.recommendations;
    recommendationsCollapsed.value = false;
    titleWarning.value = result.warning;
    if (linkDraft.value.title === existingTitle && !existingTitle.trim())
      linkDraft.value.title = (result.translated || result.original).slice(
        0,
        200,
      );
    ElMessage.success("已抓取标题，可选择译文或推荐标题");
  });
  titleBusy.value = "";
}

async function assistTitle(action: "translate" | "recommend") {
  const item = currentItem.value;
  if (!item?.title.trim() || titleBusy.value) return;
  const generation = ++titleGeneration;
  const previous = item.title;
  titleBusy.value = action;
  titleWarning.value = "";
  await act(async () => {
    const result = await post<{ titles: string[] }>("/titles/assist", {
      title: previous,
      action,
    });
    if (generation !== titleGeneration || currentItem.value !== item) return;
    if (action === "recommend") recommendations.value = result.titles;
    else {
      translatedTitle.value = result.titles[0] || "";
      recommendations.value = [
        translatedTitle.value,
        ...recommendations.value,
      ].filter(Boolean);
    }
    recommendationsCollapsed.value = false;
  });
  titleBusy.value = "";
}
</script>

<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">内容发布</div>
      <h1>发布中心</h1>
      <p>选好视频与账号，让每条内容有序发布。</p>
    </div>
    <span v-if="activeTab === 'compose'" class="draft-hint"
      ><el-icon><Select /></el-icon>草稿自动保存于本机</span
    >
  </div>
  <div class="page-tabs">
    <button
      :class="{ active: activeTab === 'compose' }"
      @click="activeTab = 'compose'"
    >
      新建发布</button
    ><button
      :class="{ active: activeTab === 'history' }"
      @click="activeTab = 'history'"
    >
      发布记录<span v-if="publishTasks.length" class="tab-count">{{
        publishTasks.length
      }}</span>
    </button>
  </div>
  <section v-if="activeTab === 'history'" class="panel">
    <TaskTable :tasks="publishTasks" />
  </section>
  <div v-else class="publish-layout">
    <div
      class="publish-editor"
      :class="{ 'youtube-source': sourceMode !== 'local' }"
      :inert="busy"
    >
      <section class="panel compose-panel material-panel">
        <div class="section-heading">
          <div>
            <span class="step-number">1</span>
            <h2>内容来源</h2>
            <span class="muted small">{{
              materials.length
                ? `已选 ${materials.length} 条视频`
                : "选择需要发布的视频"
            }}</span>
          </div>
          <div v-if="sourceMode === 'local'" class="publish-source-actions">
            <el-button
              size="small"
              type="primary"
              :icon="Upload"
              :loading="importing"
              :disabled="initializing"
              @click="fileInput?.click()"
              >上传本地视频</el-button
            >
            <el-button
              size="small"
              :icon="Plus"
              :disabled="importing || initializing"
              @click="openPicker"
              >选择素材</el-button
            >
          </div>
        </div>
        <input
          ref="fileInput"
          type="file"
          multiple
          accept=".mp4,.mov,.mkv,.avi,.m4v,.webm,.flv,.wmv"
          aria-label="上传本地视频文件"
          hidden
          :disabled="importing || initializing"
          @change="
            importVideos(
              Array.from(($event.target as HTMLInputElement).files || []),
            )
          "
        />
        <div class="source-switch" aria-label="选择内容来源">
          <button
            :class="{ active: sourceMode === 'local' }"
            :aria-pressed="sourceMode === 'local'"
            :disabled="importing"
            @click="sourceMode = 'local'"
          >
            本地素材
          </button>
          <button
            :class="{ active: sourceMode === 'youtube' }"
            :aria-pressed="sourceMode === 'youtube'"
            :disabled="importing"
            @click="sourceMode = 'youtube'"
          >
            YouTube 链接
          </button>
          <button
            :class="{ active: sourceMode === 'telegram' }"
            :aria-pressed="sourceMode === 'telegram'"
            :disabled="importing"
            @click="sourceMode = 'telegram'"
          >
            Telegram 链接
          </button>
        </div>
        <div
          v-if="importing"
          class="publish-import-progress"
          role="status"
          aria-live="polite"
        >
          <el-progress
            :percentage="importPercent"
            :format="
              (value: number) => (value === 100 ? '正在整理视频…' : value + '%')
            "
          />
          <span class="muted small"
            >正在上传
            {{ fileInput?.files?.length || "" }}
            条视频，完成后自动加入本次发布。</span
          >
        </div>
        <div v-if="sourceMode !== 'local'" class="youtube-source-form">
          <p v-if="sourceMode === 'telegram'" class="muted small">
            支持公开频道中可在网页播放的视频，下载指定消息的视频。私有频道、邀请链接及仅限客户端播放的内容暂不支持。
          </p>
          <el-input
            id="youtube-publish-url"
            :aria-label="`${linkName} 视频链接`"
            v-model="linkDraft.url"
            :placeholder="
              sourceMode === 'telegram'
                ? 'https://t.me/频道名/消息编号'
                : '粘贴 YouTube 视频或 Shorts 链接'
            "
          />
          <span v-if="linkDraft.url && !validLinkUrl" class="danger-text small"
            >请输入{{ linkName }}的{{
              sourceMode === "telegram" ? "公开频道消息" : "单条视频"
            }}链接</span
          >
          <el-button
            type="primary"
            plain
            :loading="titleBusy === 'fetch'"
            :disabled="!validLinkUrl || !!titleBusy"
            @click="fetchYoutubeTitle"
            >抓取并优化标题</el-button
          >
          <div class="source-options">
            <el-checkbox v-model="linkDraft.preprocess"
              >发布前预处理</el-checkbox
            >
            <el-checkbox
              v-if="sourceMode === 'youtube'"
              v-model="linkDraft.subtitles"
              >下载可用字幕</el-checkbox
            >
          </div>
          <p class="muted small">
            {{
              linkDraft.preprocess
                ? "下载 → 按本次参数预处理 → 发布"
                : linkDraft.audio_edit
                  ? "下载 → 添加背景音乐后发布"
                  : "下载 → 直接发布原视频"
            }}
          </p>
          <el-button
            v-if="linkDraft.preprocess"
            size="small"
            @click="processingDialog = true"
            >配置本次预处理参数</el-button
          >
        </div>
        <button
          v-else-if="!materials.length"
          class="compose-empty"
          :disabled="importing || initializing"
          @click="openPicker"
        >
          <el-icon><VideoPlay /></el-icon>
          <span>
            <strong>从素材库选择视频</strong
            ><span>支持一次选择多条视频，逐条编辑发布文案</span>
          </span>
          <el-icon><ArrowRight /></el-icon>
        </button>
        <div v-else class="selected-materials">
          <div
            v-for="(m, index) in materials"
            :key="m.id"
            class="selected-material"
            :class="{ active: current === m.id }"
            @click="current = m.id"
            @keydown.enter.self="current = m.id"
            @keydown.space.prevent.self="current = m.id"
            tabindex="0"
            role="button"
            :aria-pressed="current === m.id"
          >
            <span class="material-index">{{
              String(index + 1).padStart(2, "0")
            }}</span>
            <div class="video-thumb mini">
              <img
                v-if="m.has_thumbnail"
                :src="media(m.id, 'thumbnail')"
                alt=""
              /><el-icon v-else><VideoPlay /></el-icon>
            </div>
            <div class="material-name">
              <strong class="ellipsis">{{
                draft.items.find((i) => i.material_id === m.id)?.title ||
                "未填写标题"
              }}</strong><span class="muted small ellipsis">{{
                m.filename
              }}</span>
            </div>
            <button
              class="icon-button"
              aria-label="移除此素材"
              @click.stop="remove(m.id)"
            >
              <el-icon><Delete /></el-icon>
            </button>
          </div>
        </div>
      </section>
      <section class="panel compose-panel accounts-panel">
        <div class="section-heading">
          <div>
            <span class="step-number">2</span>
            <h2>选择账号</h2>
            <span class="muted small"
              >已选 {{ selectedAccounts.length }} 个</span
            >
          </div>
          <el-button
            v-if="accounts.some((a) => a.status === 1)"
            size="small"
            text
            type="primary"
            @click="selectAccounts"
            >{{ allAvailableSelected ? "取消全选" : "全选可用账号" }}</el-button
          >
        </div>
        <div class="platform-filters">
          <button :class="{ active: platform === 0 }" @click="platform = 0">
            全部平台</button
          ><button
            v-for="(name, id) in platformNames"
            :key="id"
            :class="{ active: platform === Number(id) }"
            @click="platform = Number(id)"
          >
            {{ name }}
          </button>
        </div>
        <el-checkbox-group
          v-if="accounts.length"
          v-model="draft.account_ids"
          class="account-options"
          ><div
            v-for="a in accounts"
            :key="a.id"
            class="account-option"
            @click="toggleAccount(a.id, a.status === 1)"
            :class="{
              chosen: draft.account_ids.includes(a.id),
              invalid: a.status !== 1,
            }"
          >
            <el-checkbox
              :value="a.id"
              :disabled="a.status !== 1"
              :aria-label="a.userName"
              @click.stop
            /><span class="platform-avatar" :class="'platform-' + a.type">{{
              platformLetters[a.type]
            }}</span
            ><span class="account-option-name"
              ><strong>{{ a.userName }}</strong
              ><small
                >{{ platformNames[a.type]
                }}<span v-if="a.status !== 1" class="danger-text">
                  · 登录已失效</span
                ></small
              ></span
            >
          </div></el-checkbox-group
        >
        <div v-else class="inline-empty">
          暂无{{ platform ? platformNames[platform] : "" }}账号，<router-link
            to="/accounts"
            >去添加账号</router-link
          >
        </div>
        <div
          v-if="selectedAccounts.some((a) => a.status !== 1)"
          class="inline-warning"
        >
          所选账号有登录失效项，请取消选择或到账号管理重新登录。
        </div>
      </section>
      <section class="panel compose-panel copy-panel">
        <div class="section-heading">
          <div>
            <span class="step-number">3</span>
            <h2>编辑文案</h2>
            <span v-if="materials.length > 1" class="muted small"
              >选择素材可切换编辑</span
            >
          </div>
          <el-button
            size="small"
            :icon="Edit"
            :disabled="sourceMode !== 'local' || !materials.length"
            @click="bulkDialog = true"
            >批量填充</el-button
          >
        </div>
        <el-form v-if="currentItem" label-position="top" class="copy-form">
          <MusicEditor
            v-model="currentItem.audio_edit"
            :material-id="currentMaterial?.id"
            :preprocess="sourceMode !== 'local' && linkDraft.preprocess"
            :processing-config="processingConfig"
            :show-batch="sourceMode === 'local' && materials.length > 1"
            @apply-all="
              (value: AudioEdit | null) => {
                draft.items = draft.items.map((item) => ({
                  ...item,
                  audio_edit: value ? { ...value } : null,
                }));
              }
            " />
          <div class="title-tools">
            <span class="muted small">标题助手</span>
            <el-button
              size="small"
              :loading="titleBusy === 'translate'"
              :disabled="!currentItem.title.trim() || !!titleBusy"
              @click="assistTitle('translate')"
              >翻译为中文</el-button
            >
            <el-button
              size="small"
              :loading="titleBusy === 'recommend'"
              :disabled="!currentItem.title.trim() || !!titleBusy"
              @click="assistTitle('recommend')"
              >AI 推荐标题</el-button
            >
          </div>
          <details
            v-if="sourceMode !== 'local' && originalTitle"
            class="original-title"
          >
            <summary class="muted small" :title="originalTitle">
              原标题 · {{ originalTitle }}
            </summary>
            <p>{{ originalTitle }}</p>
            <el-button
              size="small"
              text
              type="primary"
              @click="currentItem.title = originalTitle.slice(0, 200)"
              >使用原标题</el-button
            >
            <el-button
              v-if="translatedTitle"
              size="small"
              text
              type="primary"
              @click="currentItem.title = translatedTitle.slice(0, 200)"
              >使用中文译文</el-button
            >
          </details>
          <div v-if="recommendations.length" class="title-recommendations">
            <div class="recommendation-heading">
              <span class="muted small">{{
                recommendationsCollapsed
                  ? "已采用标题，可展开重新选择"
                  : "点击采用推荐标题"
              }}</span>
              <button
                type="button"
                class="text-link small"
                @click="recommendationsCollapsed = !recommendationsCollapsed"
              >
                {{ recommendationsCollapsed ? "展开" : "收起" }}
              </button>
            </div>
            <template v-if="!recommendationsCollapsed"
              ><button
                v-for="(suggestion, index) in recommendations"
                :key="suggestion"
                type="button"
                @click="
                  currentItem.title = suggestion;
                  recommendationsCollapsed = true;
                "
              >
                <span>{{ index + 1 }}</span>{{ suggestion }}
              </button></template
            >
          </div>
          <div v-if="titleWarning" class="title-warning small">
            {{ titleWarning }}
            <router-link to="/settings">模型设置</router-link>
          </div>
          <el-form-item label="发布标题" required
            ><el-input
              v-model="currentItem.title"
              maxlength="200"
              show-word-limit
              placeholder="为这条视频写一个标题" /></el-form-item
          ><el-form-item v-if="!onlyTencent" label="正文描述"
            ><el-input
              v-model="currentItem.description"
              type="textarea"
              :rows="3"
              maxlength="5000"
              placeholder="补充视频介绍，可不填写"
          /></el-form-item>
          <p v-if="includesTencent" class="muted small field-note">
            视频号使用标题与话题，不单独提交正文描述。
          </p>
          <el-form-item label="话题"
            ><div class="tags-row">
              <el-select
                v-model="currentItem.tags"
                multiple
                filterable
                allow-create
                default-first-option
                placeholder="输入话题后按回车，可添加多个"
                ><el-option
                  v-for="tag in currentItem.tags"
                  :key="tag"
                  :label="tag"
                  :value="tag" /></el-select
              ><el-select
                v-model="selectionTemplate"
                placeholder="使用话题模板"
                clearable
                @change="
                  (value: string) => {
                    if (value && currentItem)
                      currentItem.tags = [...templateOptions[value]];
                  }
                "
                ><el-option
                  v-for="(_, name) in templateOptions"
                  :key="name"
                  :value="name"
                  :label="name"
              /></el-select></div></el-form-item
        ></el-form>
        <div v-else class="inline-empty">
          选择素材后，在这里编辑标题、正文与话题。
        </div>
      </section>
    </div>
    <aside class="publish-preview">
      <section class="panel preview-panel">
        <div class="section-heading">
          <h2>视频预览</h2>
          <span class="muted small">{{
            sourceMode !== "local"
              ? "链接视频"
              : materials.length
                ? `${materials.findIndex((m) => m.id === current) + 1} / ${materials.length}`
                : "未选择"
          }}</span>
        </div>
        <div class="preview-stage">
          <video
            v-if="currentMaterial"
            :key="currentMaterial.id"
            :src="media(currentMaterial.id)"
            controls
            preload="metadata"
            @error="previewFailed = true"
          />
          <div v-else class="preview-placeholder">
            <el-icon><VideoPlay /></el-icon
            ><span>{{
              sourceMode !== "local"
                ? "下载完成后可在素材库预览"
                : "选中视频后在此预览"
            }}</span>
          </div>
        </div>
        <div v-if="previewFailed" class="preview-fallback">
          <span>当前格式暂无法播放</span
          ><el-button
            size="small"
            text
            type="primary"
            @click="previewMaterial = currentMaterial || null"
            >兼容预览</el-button
          >
        </div>
        <div class="preview-copy">
          <strong>{{ currentItem?.title || "视频标题" }}</strong>
          <p>{{ currentItem?.description || "填写文案后将在这里预览" }}</p>
          <span class="tag-text">{{
            currentItem?.tags.map((t) => "#" + t).join(" ")
          }}</span>
        </div>
      </section>
      <section class="panel summary-panel">
        <h2>发布摘要</h2>
        <dl>
          <dt>发布方式</dt>
          <dd>
            {{ sourceMode !== "local" ? "下载后自动发布" : "立即发布" }}
          </dd>
          <dt>视频来源</dt>
          <dd>
            {{
              sourceMode !== "local"
                ? `${linkName} 链接`
                : `本地 ${materials.length} 条`
            }}
          </dd>
          <dt v-if="sourceMode !== 'local'">预处理</dt>
          <dd v-if="sourceMode !== 'local'">
            {{ linkDraft.preprocess ? "已开启" : "已跳过" }}
          </dd>
          <dt>背景音乐</dt>
          <dd>
            {{
              currentItem?.audio_edit
                ? currentItem.audio_edit.mode === "mix"
                  ? "混合原声"
                  : "替换原声"
                : "未添加"
            }}
          </dd>
          <dt>目标账号</dt>
          <dd>{{ selectedAccounts.length }} 个</dd>
          <dt>预计发布</dt>
          <dd>
            <strong class="primary-text">{{ expected }} 条</strong>
          </dd>
        </dl>
        <div class="summary-note">
          {{
            sourceMode !== "local"
              ? linkDraft.preprocess
                ? "下载与预处理成功后自动发布到所选账号，进度可在发布记录中查看。"
                : linkDraft.audio_edit
                  ? "下载并完成配乐后发布，原视频保留。"
                  : "下载成功后直接发布原视频，进度可在发布记录中查看。"
              : "配乐素材加工完成后发布，多账号共用成品；进度可在发布记录中查看。"
          }}
        </div>
      </section>
    </aside>
    <div class="publish-footer">
      <div>
        <strong>{{ expected }} 条发布任务</strong
        ><span class="muted small"
          >{{ videoCount }} 条视频 · {{ selectedAccounts.length }} 个账号</span
        >
      </div>
      <div>
        <el-button
          text
          :disabled="
            importing ||
            (sourceMode === 'local' ? !materials.length : !linkDraft.url)
          "
          @click="
            confirm('清空尚未提交的素材、文案和账号选择？', '清空草稿').then(
              (ok) => {
                if (ok) {
                  if (sourceMode !== 'local')
                    linkDraft = restoreYouTubeDraft(null);
                  else {
                    draft = emptyDraft();
                    materials = [];
                    current = null;
                  }
                }
              },
            )
          "
          >清空草稿</el-button
        ><el-button
          type="primary"
          size="large"
          :icon="Promotion"
          :disabled="!canSubmit"
          :loading="busy"
          @click="submit"
          >{{ sourceMode !== "local" ? "下载并发布" : "开始发布" }}</el-button
        >
      </div>
    </div>
  </div>
  <el-dialog
    v-model="processingDialog"
    title="本次预处理参数"
    width="min(680px, 94vw)"
  >
    <ProcessingOptions v-model="processingConfig" />
    <template #footer>
      <el-button @click="processingConfig = { ...savedProcessingConfig }"
        >恢复全局参数</el-button
      >
      <el-button type="primary" @click="processingDialog = false"
        >完成配置</el-button
      >
    </template>
  </el-dialog>
  <el-dialog
    v-model="picker"
    title="选择视频素材"
    width="min(900px, 94vw)"
    destroy-on-close
    ><MaterialBrowser v-model="picked" compact /><template #footer
      ><span class="dialog-selection">已选 {{ picked.length }} 条</span
      ><el-button @click="picker = false">取消</el-button
      ><el-button type="primary" @click="applySelection"
        >确定选择</el-button
      ></template
    ></el-dialog
  >
  <el-dialog v-model="bulkDialog" title="批量填充文案" width="520px"
    ><p class="muted small">
      仅勾选的字段会覆盖所有选中素材，未勾选的内容保持不变。
    </p>
    <el-form label-position="top"
      ><el-form-item
        ><el-checkbox v-model="fillTitle">统一标题</el-checkbox
        ><el-input
          v-if="fillTitle"
          v-model="bulkTitle"
          placeholder="所有视频使用此标题" /></el-form-item
      ><el-form-item
        ><el-checkbox v-model="fillDescription">填充正文</el-checkbox
        ><el-input
          v-if="fillDescription"
          v-model="bulkDescription"
          type="textarea"
          :rows="3"
          placeholder="留空将清空已有正文" /></el-form-item
      ><el-form-item
        ><el-checkbox v-model="fillTags">填充话题</el-checkbox
        ><el-input
          v-if="fillTags"
          v-model="bulkTags"
          placeholder="多个话题用中文或英文逗号分隔" /></el-form-item></el-form
    ><template #footer
      ><el-button @click="bulkDialog = false">取消</el-button
      ><el-button type="primary" @click="bulkFill"
        >应用到 {{ materials.length }} 条素材</el-button
      ></template
    ></el-dialog
  >
</template>

<style scoped>
.material-panel > .section-heading {
  flex-wrap: wrap;
}
.publish-source-actions {
  margin-left: auto;
}
.publish-source-actions .el-button + .el-button {
  margin-left: 0;
}
.publish-import-progress {
  padding: 8px 12px;
}
.publish-import-progress .el-progress {
  margin-bottom: 6px;
}
</style>
