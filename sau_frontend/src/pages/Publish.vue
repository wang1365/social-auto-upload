<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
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
  type Task,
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
import CoverPicker from "../components/CoverPicker.vue";
import { emptyFlow, restoreFlow } from "../publish-flow";

const draft = ref(restoreDraft(localStorage.getItem("sau-publish-draft-v2")));
const flow = ref(restoreFlow(localStorage.getItem("sau-publish-flow-v1")));
const flowTasks = ref<Task[]>([]);
const flowError = ref("");
const coverBusy = ref(false);
const waiting = computed(
  () => !!flow.value.download || flow.value.jobs.length > 0,
);
watch(
  flow,
  (value) => localStorage.setItem("sau-publish-flow-v1", JSON.stringify(value)),
  { deep: true, flush: "sync" },
);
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
  flow.value.step === 1 && sourceMode.value !== "local"
    ? Number(!!validLinkUrl.value)
    : materials.value.length,
);
let titleGeneration = 0;
for (const [value, key] of [
  [youtubeDraft, "sau-youtube-publish-draft"],
  [telegramDraft, "sau-telegram-publish-draft"],
] as const) {
  watch(value, (draft) => localStorage.setItem(key, JSON.stringify(draft)), {
    deep: true,
  });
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
  materials.value.find((m) => m.id === current.value),
);
const currentItem = computed(() =>
  flow.value.step === 1 && sourceMode.value !== "local"
    ? linkDraft.value
    : draft.value.items.find((m) => m.material_id === current.value),
);
const currentUploadItem = computed(() =>
  draft.value.items.find((item) => item.material_id === current.value),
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
        (t.payload.workflow === "publish" ||
          (Array.isArray(t.payload.publish_jobs) &&
            t.payload.publish_jobs.length > 0))),
  ),
);
const expected = computed(
  () => videoCount.value * selectedAccounts.value.length,
);
const canSubmit = computed(
  () =>
    flow.value.step === 3 &&
    !coverBusy.value &&
    !waiting.value &&
    !initializing.value &&
    !importing.value &&
    expected.value > 0 &&
    draft.value.items.every((i) => i.title.trim()) &&
    !(includesTencent.value && draft.value.items.some((i) => i.cover_id)) &&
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
    if (fromLibrary.length) {
      sourceMode.value = "local";
      flow.value = emptyFlow();
    }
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
  await pollFlow();
  flowTimer = setInterval(() => {
    void pollFlow();
  }, 1500);
});
let flowTimer: ReturnType<typeof setInterval> | undefined;
onUnmounted(() => {
  clearInterval(flowTimer);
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
function enterProcessing() {
  flow.value.inputs = draft.value.items.map((item) => ({
    ...item,
    tags: [...item.tags],
    cover_id: null,
    audio_edit: null,
  }));
  flow.value.jobs = [];
  flow.value.step = 2;
  flowError.value = "";
}
async function startSource() {
  if (busy.value || waiting.value || initializing.value || importing.value)
    return;
  if (sourceMode.value === "local") {
    if (materials.value.length) enterProcessing();
    return;
  }
  if (!validLinkUrl.value) return;
  busy.value = true;
  try {
    const body = {
      url: validLinkUrl.value,
      account_ids: [],
      preprocess: false,
      subtitles: false,
      workflow: "publish",
    };
    const content = JSON.stringify([sourceMode.value, body]);
    let key = crypto.randomUUID();
    try {
      const prior = JSON.parse(
        localStorage.getItem("sau-publish-download-request") || "null",
      );
      if (prior?.content === content && typeof prior.key === "string")
        key = prior.key;
    } catch {
      /* Discard a damaged request cache. */
    }
    localStorage.setItem(
      "sau-publish-download-request",
      JSON.stringify({ key, content }),
    );
    const result = await post<{ id: string }>(
      `/${sourceMode.value}/downloads`,
      { ...body, request_key: key },
    );
    flow.value.download = {
      id: result.id,
      title: linkDraft.value.title,
      description: linkDraft.value.description,
      tags: [...linkDraft.value.tags],
    };
    localStorage.removeItem("sau-publish-download-request");
    flowError.value = "";
    ElMessage.success("已开始下载，完成后进入预处理，不会自动上传");
    await refresh();
  } catch (error) {
    ElMessage.error((error as Error).message);
  } finally {
    busy.value = false;
  }
  await pollFlow();
}
let polling = false;
async function pollFlow() {
  if (polling || initializing.value || busy.value) return;
  const ids = flow.value.download
    ? [flow.value.download.id]
    : flow.value.jobs.map((job) => job.taskId);
  if (!ids.length) return;
  polling = true;
  const signature = JSON.stringify(ids);
  try {
    const tasks = await Promise.all(ids.map((id) => api<Task>(`/tasks/${id}`)));
    const currentIds = flow.value.download
      ? [flow.value.download.id]
      : flow.value.jobs.map((job) => job.taskId);
    if (JSON.stringify(currentIds) !== signature) return;
    flowTasks.value = tasks;
    flowError.value = "";
    if (tasks.some((task) => task.status !== "succeeded")) return;
    if (flow.value.download) {
      const row = await api<Material>(
        `/materials/${tasks[0]!.result.materialId}`,
      );
      const saved = flow.value.download;
      if (!saved || saved.id !== ids[0]) return;
      const item = makeItem(row);
      item.title = saved.title.trim() || item.title;
      item.description = saved.description;
      item.tags = [...saved.tags];
      materials.value = [row];
      draft.value.items = [item];
      current.value = row.id;
      flow.value.download = null;
      enterProcessing();
      ElMessage.success("下载完成，请确认预处理设置");
    } else if (flow.value.jobs.length === flow.value.inputs.length) {
      const ready = await Promise.all(
        flow.value.jobs.map(async (job) => {
          const task = tasks.find((t) => t.id === job.taskId)!;
          const id = Number(
            task.result.materialId || task.result.processedMaterialId,
          );
          const row = await api<Material>(`/materials/${id}`);
          const item = flow.value.inputs.find(
            (i) => i.material_id === job.materialId,
          )!;
          return {
            row,
            item: {
              ...item,
              material_id: id,
              cover_id: null,
              audio_edit: null,
            },
          };
        }),
      );
      if (JSON.stringify(flow.value.jobs.map((j) => j.taskId)) !== signature)
        return;
      materials.value = ready.map((r) => r.row);
      draft.value.items = ready.map((r) => r.item);
      current.value = materials.value[0]?.id || null;
      flow.value.jobs = [];
      flow.value.step = 3;
      ElMessage.success("预处理完成，请设置封面并确认上传");
    }
  } catch (error) {
    flowError.value = (error as Error).message;
  } finally {
    polling = false;
  }
}
async function processVideos() {
  if (busy.value || initializing.value) return;
  busy.value = true;
  try {
    if (!flow.value.visual && !flow.value.audio) {
      draft.value.items = flow.value.inputs.map((item) => ({
        ...item,
        cover_id: null,
        audio_edit: null,
      }));
      materials.value = await Promise.all(
        draft.value.items.map((item) =>
          api<Material>(`/materials/${item.material_id}`),
        ),
      );
      current.value = materials.value[0]?.id || null;
      flow.value.step = 3;
      return;
    }
    for (const item of flow.value.inputs) {
      if (flow.value.jobs.some((job) => job.materialId === item.material_id))
        continue;
      const result = await post<{ id: string }>("/processing", {
        material_id: item.material_id,
        preprocess: flow.value.visual,
        processing_config: flow.value.visual
          ? processingConfig.value
          : undefined,
        audio_edit: flow.value.audio,
        workflow: "publish",
      });
      flow.value.jobs.push({ materialId: item.material_id, taskId: result.id });
    }
    await refresh();
  } catch (error) {
    flowError.value = (error as Error).message;
  } finally {
    busy.value = false;
  }
  await pollFlow();
}
async function retryFlowTask(task: Task) {
  await act(async () => {
    const result = await post<{ id: string }>(`/tasks/${task.id}/retry`);
    if (flow.value.download?.id === task.id) flow.value.download.id = result.id;
    const job = flow.value.jobs.find((job) => job.taskId === task.id);
    if (job) job.taskId = result.id;
    flowTasks.value = [];
    await pollFlow();
  });
}
async function backToProcessing() {
  await act(async () => {
    flow.value.inputs = flow.value.inputs.map((item, index) => ({
      ...item,
      title: draft.value.items[index]?.title || item.title,
      description: draft.value.items[index]?.description || "",
      tags: draft.value.items[index]?.tags || item.tags,
    }));
    materials.value = await Promise.all(
      flow.value.inputs.map((item) =>
        api<Material>(`/materials/${item.material_id}`),
      ),
    );
    draft.value.items = flow.value.inputs.map((item) => ({
      ...item,
      cover_id: null,
    }));
    current.value = materials.value[0]?.id || null;
    flow.value.step = 2;
  });
}
async function clearFlow() {
  if (
    !(await confirm(
      "清空本次流程的草稿？已下载或处理的视频会保留在素材库。",
      "清空草稿",
    ))
  )
    return;
  flow.value = emptyFlow();
  flowTasks.value = [];
  flowError.value = "";
  if (sourceMode.value !== "local") linkDraft.value = restoreYouTubeDraft(null);
  draft.value = emptyDraft();
  materials.value = [];
  current.value = null;
}
async function submit() {
  if (!canSubmit.value || busy.value) return;
  if (
    !(await confirm(
      `即将上传 ${draft.value.items.length} 条视频至 ${selectedAccounts.value.length} 个账号，共 ${expected.value} 条发布任务。请确认成片、封面与文案。`,
      "确认上传发布",
    ))
  )
    return;
  busy.value = true;
  try {
    await act(async () => {
      const batch = await post<Batch>("/publish-batches", draft.value);
      ElMessage.success(`已提交 ${batch.tasks.length} 条上传任务`);
      draft.value = emptyDraft();
      flow.value = emptyFlow();
      flowTasks.value = [];
      materials.value = [];
      current.value = null;
      localStorage.removeItem("sau-publish-draft-v2");
      activeTab.value = "history";
      await refresh();
    });
  } finally {
    busy.value = false;
  }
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
  <div v-else class="publish-layout workflow-layout">
    <div class="workflow-heading">
      <el-steps :active="flow.step - 1" finish-status="success" align-center>
        <el-step title="1. 下载" description="下载视频或选择本地素材" />
        <el-step title="2. 预处理" description="配置画面和配乐，预览成片" />
        <el-step title="3. 上传" description="选择封面、文案和账号" />
      </el-steps>
    </div>
    <section
      v-if="waiting || flowError"
      class="panel workflow-status"
      aria-live="polite"
    >
      <h2>{{ flow.step === 1 ? "下载进度" : "预处理进度" }}</h2>
      <p class="muted small">
        完成后进入下一步，不会自动上传。离开页面后任务继续运行，返回可继续。
      </p>
      <p v-if="flowError" class="danger-text">{{ flowError }}</p>
      <div v-for="task in flowTasks" :key="task.id" class="workflow-task">
        <span>{{ task.title }} · {{ task.phase }}</span>
        <el-progress v-if="task.progress != null" :percentage="task.progress" />
        <p v-if="task.error" class="danger-text small">{{ task.error }}</p>
        <el-button size="small" @click="drawerTask = task.id"
          >查看任务</el-button
        >
        <el-button
          v-if="['failed', 'interrupted'].includes(task.status)"
          size="small"
          @click="retryFlowTask(task)"
          >重试此步骤</el-button
        >
      </div>
      <el-button
        v-if="flowTasks.some((t) => t.status === 'cancelled')"
        @click="clearFlow"
        >重新开始</el-button
      >
    </section>
    <div
      class="publish-editor"
      :class="{ 'youtube-source': sourceMode !== 'local' }"
      :inert="busy || (waiting && flow.step === 1)"
    >
      <section
        v-if="flow.step !== 2"
        class="panel compose-panel material-panel"
      >
        <div class="section-heading">
          <div>
            <span class="step-number">{{ flow.step }}</span>
            <h2>{{ flow.step === 1 ? "内容来源" : "待上传视频" }}</h2>
            <span class="muted small">{{
              materials.length
                ? `已选 ${materials.length} 条视频`
                : "选择需要发布的视频"
            }}</span>
          </div>
          <div
            v-if="flow.step === 1 && sourceMode === 'local'"
            class="publish-source-actions"
          >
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
        <div
          v-if="flow.step === 1"
          class="source-switch"
          aria-label="选择内容来源"
        >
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
        <div
          v-if="flow.step === 1 && sourceMode !== 'local'"
          class="youtube-source-form"
        >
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
          <el-input
            v-model="linkDraft.title"
            placeholder="为这条视频写一个标题"
            aria-label="预填发布标题"
            maxlength="200"
          />
          <div v-if="recommendations.length" class="title-recommendations">
            <span class="muted small">点击采用推荐标题，上传前仍可修改</span>
            <button
              v-for="suggestion in recommendations"
              :key="suggestion"
              type="button"
              @click="linkDraft.title = suggestion"
            >
              {{ suggestion }}
            </button>
          </div>
          <p class="muted small">
            下载完成后进入预处理，上传前可以预览并设置封面。
          </p>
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
              v-if="flow.step === 1"
              @click.stop="remove(m.id)"
            >
              <el-icon><Delete /></el-icon>
            </button>
          </div>
        </div>
      </section>
      <section
        v-if="flow.step === 2"
        class="panel compose-panel processing-step"
      >
        <div class="section-heading">
          <h2>预处理设置</h2>
          <span class="muted small"
            >{{ flow.inputs.length }} 条视频使用相同设置</span
          >
        </div>
        <div :inert="waiting || busy">
          <el-checkbox v-model="flow.visual">启用画面预处理</el-checkbox>
          <el-button
            v-if="flow.visual"
            text
            @click="processingConfig = { ...savedProcessingConfig }"
            >恢复全局参数</el-button
          >
          <ProcessingOptions
            v-if="flow.visual"
            v-model="processingConfig"
            :material-id="currentMaterial?.id"
          />
          <MusicEditor
            v-model="flow.audio"
            :material-id="currentMaterial?.id"
            :preprocess="flow.visual"
            :processing-config="processingConfig"
          />
        </div>
        <p class="muted small">
          处理会生成新视频，原片保留；处理成功后再从成片中选择封面。
        </p>
        <div v-if="flow.inputs.length > 1" class="source-options">
          <el-button
            v-for="(item, index) in flow.inputs"
            :key="item.material_id"
            size="small"
            @click="current = item.material_id"
            >预览视频 {{ index + 1 }}</el-button
          >
        </div>
      </section>
      <section
        v-if="flow.step === 3"
        class="panel compose-panel accounts-panel"
      >
        <div class="section-heading">
          <div>
            <h2>选择上传账号</h2>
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
      <section v-if="flow.step === 3" class="panel compose-panel copy-panel">
        <div class="section-heading">
          <div>
            <h2>封面与文案</h2>
            <span v-if="materials.length > 1" class="muted small"
              >选择素材可切换编辑</span
            >
          </div>
          <el-button
            size="small"
            :icon="Edit"
            :disabled="!materials.length"
            @click="bulkDialog = true"
            >批量填充</el-button
          >
        </div>
        <el-form v-if="currentItem" label-position="top" class="copy-form">
          <CoverPicker
            v-if="currentMaterial && currentUploadItem"
            :key="currentMaterial.id"
            v-model="currentUploadItem.cover_id"
            :material-id="currentMaterial.id"
            :show-crops="selectedAccounts.some((a) => a.type === 3)"
            @busy="coverBusy = $event" />
          <p
            v-if="includesTencent && draft.items.some((i) => i.cover_id)"
            class="danger-text small"
          >
            视频号暂不支持自定义封面。请使用平台默认封面，或取消视频号账号。
          </p>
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
            materials.length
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
      <section v-if="flow.step === 3" class="panel summary-panel">
        <h2>发布摘要</h2>
        <dl>
          <dt>发布方式</dt>
          <dd>确认后上传发布</dd>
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
            {{ flow.visual ? "已完成" : "已跳过" }}
          </dd>
          <dt>背景音乐</dt>
          <dd>
            {{
              flow.audio
                ? flow.audio.mode === "mix"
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
          请检查成片和封面，确认后点击“上传发布”。多账号共用成片，每条视频保留自己的封面。
        </div>
      </section>
    </aside>
    <div class="publish-footer">
      <div>
        <strong>{{
          flow.step === 3
            ? `${expected} 条发布任务`
            : `第 ${flow.step} 步 / 共 3 步`
        }}</strong><span class="muted small">{{
          flow.step === 3
            ? `${videoCount} 条视频 · ${selectedAccounts.length} 个账号`
            : "下载 → 预处理 → 上传"
        }}</span>
      </div>
      <div>
        <el-button
          text
          :disabled="
            busy ||
            importing ||
            coverBusy ||
            (waiting && !flowTasks.length) ||
            flowTasks.some((t) => ['queued', 'running'].includes(t.status))
          "
          @click="clearFlow"
          >清空草稿</el-button
        >
        <template v-if="flow.step === 1">
          <el-button
            type="primary"
            size="large"
            :loading="busy || importing"
            :disabled="
              initializing ||
              waiting ||
              !!titleBusy ||
              (sourceMode === 'local' ? !materials.length : !validLinkUrl)
            "
            @click="startSource"
            >{{
              sourceMode === "local" ? "下一步：预处理" : "开始下载"
            }}</el-button
          >
        </template>
        <template v-else-if="flow.step === 2">
          <el-button :disabled="busy || waiting" @click="flow.step = 1"
            >上一步：内容来源</el-button
          >
          <el-button
            type="primary"
            size="large"
            :loading="busy"
            :disabled="
              initializing ||
              !flow.inputs.length ||
              (waiting && flow.jobs.length >= flow.inputs.length)
            "
            @click="processVideos"
            >{{
              waiting
                ? "继续提交预处理"
                : flow.visual || flow.audio
                  ? "开始预处理"
                  : "跳过预处理，进入上传"
            }}</el-button
          >
        </template>
        <template v-else>
          <el-button :disabled="busy || coverBusy" @click="backToProcessing"
            >上一步：预处理</el-button
          >
          <el-button
            type="primary"
            size="large"
            :icon="Promotion"
            :disabled="!canSubmit"
            :loading="busy"
            @click="submit"
            >上传发布</el-button
          >
        </template>
      </div>
    </div>
  </div>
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
.workflow-layout {
  grid-template-columns: minmax(0, 1fr) 280px;
  grid-template-rows: auto;
  grid-auto-rows: auto;
  align-content: start;
  align-items: start;
  overflow-y: auto;
  padding-bottom: 100px;
}
.workflow-layout .publish-editor {
  display: flex;
  flex-direction: column;
  grid-column: 1;
  grid-row: auto;
  min-width: 0;
  overflow: visible;
}
.workflow-layout .compose-panel {
  grid-column: auto;
  grid-row: auto;
  overflow: visible;
  flex: none;
}
.workflow-layout .copy-form {
  overflow: visible;
  flex: none;
}
.workflow-layout .selected-materials {
  max-height: 240px;
  overflow-y: auto;
}
.workflow-layout .publish-preview {
  grid-column: 2;
  grid-row: auto;
  overflow: visible;
}
.workflow-layout .publish-footer {
  position: fixed;
  left: var(--sidebar-width);
  right: 0;
  bottom: 0;
  flex-wrap: wrap;
  gap: 8px;
  z-index: 15;
}
.workflow-layout .publish-footer > div {
  flex-wrap: wrap;
  gap: 8px;
}
@media (max-width: 780px) {
  .workflow-layout {
    display: flex;
    flex-direction: column;
    overflow: visible;
  }
  .workflow-layout > * {
    width: 100%;
    min-width: 0;
  }
  .workflow-layout .publish-preview {
    display: flex;
    flex-direction: column;
  }
  .workflow-layout .publish-footer {
    left: 68px;
    right: 0;
    width: auto;
    padding: 8px 10px;
  }
  .workflow-layout .publish-footer > div:first-child {
    display: none;
  }
  .workflow-layout .publish-footer > div:last-child {
    flex: 1;
    justify-content: flex-end;
  }
  .workflow-layout .publish-footer .el-button {
    margin-left: 0;
  }
  .workflow-layout .publish-footer .el-button--large {
    padding: 0 12px;
  }
  .workflow-heading :deep(.el-step__description) {
    display: none;
  }
}
.workflow-heading,
.workflow-status {
  grid-column: 1 / -1;
}
.workflow-heading {
  padding: 14px 0 24px;
}
.workflow-status {
  padding: 20px;
}
.workflow-task {
  padding: 8px 0;
  border-bottom: 1px solid #eef0f4;
}
.processing-step {
  padding: 22px;
}
.processing-step :deep(.processing-options) {
  margin-top: 18px;
}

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
