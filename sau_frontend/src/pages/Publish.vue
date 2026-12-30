<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Plus,
  VideoPlay,
  Promotion,
  Delete,
  Select,
  Edit,
  Upload,
  FolderOpened,
} from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import {
  api,
  ApiError,
  media,
  post,
  upload,
  type Batch,
  type Material,
  type PublishItem,
  type Task,
  type Favorite,
} from "../api";
import {
  act,
  confirm,
  registerYouTubeCookieRecoveryHandler,
  draftPlatforms,
  drawerTask,
  platformNames,
  previewMaterial,
  refresh,
  state,
  titleOf,
} from "../state";
import { appendTags, emptyDraft, fillItems, restoreDraft } from "../draft";
import MaterialBrowser from "../components/MaterialBrowser.vue";
import TaskTable from "../components/TaskTable.vue";
import ProcessingOptions from "../components/ProcessingOptions.vue";
import MusicEditor from "../components/MusicEditor.vue";
import type { AudioEdit } from "../audio-edit";
import { restoreYouTubeDraft, youtubeVideoUrl } from "../youtube-publish";
import { telegramVideoUrl } from "../telegram-publish";
import CoverPicker from "../components/CoverPicker.vue";
import { withPublishedWarning } from "../published-warning";
import { emptyFlow, restoreFlow } from "../publish-flow";
import PlatformLogo from "../components/PlatformLogo.vue";
import {
  openNewPublishWorkspace,
  readPublishWorkspace,
  removePublishWorkspace,
  writePublishWorkspace,
} from "../publish-workspace";

const draft = ref(
  restoreDraft(readPublishWorkspace("draft", "sau-publish-draft-v2")),
);
const flow = ref(
  restoreFlow(readPublishWorkspace("flow", "sau-publish-flow-v1")),
);
const publishMode = ref(
  readPublishWorkspace("mode", "sau-publish-mode") === "automatic"
    ? "automatic"
    : "staged",
);
const oneStep = computed(
  () =>
    publishMode.value === "automatic" &&
    sourceMode.value !== "local" &&
    flow.value.step === 1,
);
/** Steps 1 and 2 show a single editor panel; it should own the viewport height. */
const singlePanel = computed(
  () => !oneStep.value && (flow.value.step === 1 || flow.value.step === 2),
);
watch(publishMode, (value) => writePublishWorkspace("mode", value));
const flowTasks = ref<Task[]>([]);
const flowError = ref("");
const coverBusy = ref(false);
const processingOpen = ref(false);
const waiting = computed(
  () => !!flow.value.download || flow.value.jobs.length > 0,
);
watch(flow, (value) => writePublishWorkspace("flow", JSON.stringify(value)), {
  deep: true,
  flush: "sync",
});
const savedSource = readPublishWorkspace(
  "source-mode",
  "sau-publish-source-mode",
);
const sourceMode = ref<"local" | "youtube" | "telegram">(
  savedSource === "youtube" || savedSource === "telegram"
    ? savedSource
    : "local",
);
const youtubeDraft = ref(
  restoreYouTubeDraft(
    readPublishWorkspace("youtube-draft", "sau-youtube-publish-draft"),
  ),
);
const telegramDraft = ref(
  restoreYouTubeDraft(
    readPublishWorkspace("telegram-draft", "sau-telegram-publish-draft"),
  ),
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
const processingPreview = ref("");
const processingPaneRatio = ref(
  Math.min(
    72,
    Math.max(
      28,
      Number(
        readPublishWorkspace(
          "processing-pane-ratio",
          "sau-processing-pane-ratio-v2",
        ),
      ) || 66.6667,
    ),
  ),
);
const processingWorkspaceStyle = computed(
  () =>
    ({
      "--processing-left": `${processingPaneRatio.value}%`,
    }) as Record<string, string>,
);
let stopProcessingResize: (() => void) | undefined;
function startProcessingResize(event: PointerEvent) {
  const workspace = (event.currentTarget as HTMLElement).closest(
    ".processing-workspace",
  );
  if (!workspace) return;
  event.preventDefault();
  const move = (moveEvent: PointerEvent) => {
    const rect = workspace.getBoundingClientRect();
    const divider = 10;
    const available = Math.max(1, rect.width - divider);
    const ratio = ((moveEvent.clientX - rect.left) / available) * 100;
    processingPaneRatio.value = Math.min(72, Math.max(28, ratio));
  };
  const stop = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", stop);
    document.body.classList.remove("is-resizing-processing");
    writePublishWorkspace(
      "processing-pane-ratio",
      String(Math.round(processingPaneRatio.value)),
    );
    stopProcessingResize = undefined;
  };
  stopProcessingResize?.();
  stopProcessingResize = stop;
  document.body.classList.add("is-resizing-processing");
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", stop, { once: true });
}
watch(
  processingConfig,
  (value) => {
    writePublishWorkspace("processing-config", JSON.stringify(value));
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
  [youtubeDraft, "youtube-draft"],
  [telegramDraft, "telegram-draft"],
] as const) {
  watch(value, (draft) => writePublishWorkspace(key, JSON.stringify(draft)), {
    deep: true,
  });
}
watch(
  [sourceMode, validLinkUrl],
  () => {
    titleGeneration++;
    titleBusy.value = "";
    originalTitle.value = "";
    translatedTitle.value = "";
    recommendations.value = [];
    titleWarning.value = "";
  },
  { flush: "sync" },
);
const materials = ref<Material[]>([]);
const fileInput = ref<HTMLInputElement>();
const importing = ref(false);
const importPercent = ref(0);
const picker = ref(false);
const picked = ref<Material[]>([]);
const current = ref<number | null>(null);
watch([sourceMode, current], () => {
  writePublishWorkspace("source-mode", sourceMode.value);
  previewFailed.value = false;
});
watch(current, () => {
  if (titleBusy.value === "fetch") return;
  titleGeneration++;
  titleBusy.value = "";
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
  state.accounts
    .filter((a) => !platform.value || a.type === platform.value)
    .sort((a, b) => Number(b.status === 1) - Number(a.status === 1)),
);
const selectedAccounts = computed(() =>
  state.accounts.filter((a) => draft.value.account_ids.includes(a.id)),
);
/** 暂存草稿支持小红书、抖音、快手：全部所选账号都在支持列表里才允许勾选 */
const draftOnlyAvailable = computed(
  () =>
    selectedAccounts.value.length > 0 &&
    selectedAccounts.value.every((a) => draftPlatforms.has(a.type)),
);
const draftTargets = computed(() =>
  [
    ...new Set(
      selectedAccounts.value
        .filter((a) => draftPlatforms.has(a.type))
        .map((a) => platformNames[a.type]),
    ),
  ].join("、"),
);
watch(draftOnlyAvailable, (available) => {
  if (!available) draft.value.draft_only = false;
});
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
/** 竖版或横版任一封面都算自定义封面（视频号两个都不支持） */
const hasCustomCover = computed(() =>
  draft.value.items.some((i) => i.cover_id || i.cover_landscape_id),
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
    !(includesTencent.value && hasCustomCover.value) &&
    !titleBusy.value &&
    selectedAccounts.value.every((a) => a.status === 1),
);
const canAutoSubmit = computed(
  () =>
    oneStep.value &&
    !busy.value &&
    !waiting.value &&
    !initializing.value &&
    !importing.value &&
    !titleBusy.value &&
    !!validLinkUrl.value &&
    !!linkDraft.value.title.trim() &&
    selectedAccounts.value.length > 0 &&
    selectedAccounts.value.every((a) => a.status === 1),
);
/** Why the primary action is unavailable, shown next to the button. */
const blockedReason = computed(() => {
  if (initializing.value || busy.value || importing.value) return "";
  if (oneStep.value) {
    if (!validLinkUrl.value) return `先填入${linkName.value}链接`;
    if (!linkDraft.value.title.trim()) return "先填写发布标题";
    if (!selectedAccounts.value.length) return "先选择至少 1 个账号";
    if (!selectedAccounts.value.every((a) => a.status === 1))
      return "移除登录失效的账号";
    return "";
  }
  if (flow.value.step === 1) {
    if (sourceMode.value === "local") {
      return materials.value.length ? "" : "先选择至少 1 条视频";
    }
    return validLinkUrl.value ? "" : "先填入有效链接";
  }
  if (flow.value.step === 3) {
    if (!selectedAccounts.value.length) return "先选择至少 1 个账号";
    if (!selectedAccounts.value.every((a) => a.status === 1))
      return "移除登录失效的账号";
    if (draft.value.items.some((i) => !i.title.trim()))
      return "补全每条视频的标题";
    if (includesTencent.value && hasCustomCover.value)
      return "视频号不支持自定义封面";
    if (coverBusy.value) return "封面处理中";
    return "";
  }
  return "";
});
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
      writePublishWorkspace("draft", JSON.stringify(value));
    }
  },
  { deep: true },
);
watch(current, () => {
  previewFailed.value = false;
  processingPreview.value = "";
});
watch(
  () => flow.value.step,
  () => {
    processingPreview.value = "";
  },
);
watch(
  () => flow.value.visual,
  (enabled) => {
    if (!enabled) processingPreview.value = "";
  },
);
let flowTimer: ReturnType<typeof setInterval> | undefined;
let unregisterYouTubeRecovery: (() => void) | undefined;
onMounted(async () => {
  unregisterYouTubeRecovery = registerYouTubeCookieRecoveryHandler(
    async (failedTask, retriedTaskId) => {
      if (flow.value.download?.id !== failedTask.id) return false;
      flow.value.download.id = retriedTaskId;
      flowTasks.value = [];
      flowError.value = "";
      await pollFlow();
      return true;
    },
  );
  await act(async () => {
    if (!state.loaded) await refresh();
    draft.value.account_ids = draft.value.account_ids.filter((id) =>
      state.accounts.some((a) => a.id === id),
    );
    const fromLibrary = JSON.parse(
      sessionStorage.getItem("sau-publish-selection") || "[]",
    ) as number[];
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
      ids.map((id) =>
        api<Material>(`/materials/${id}`).catch((error) => {
          // 从素材库合并时，仅移除确认已删除的素材，避免网络异常覆盖原草稿。
          if (fromLibrary.length && !(error instanceof ApiError && error.status === 404))
            throw error;
          return null;
        }),
      ),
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
    if (fromLibrary.length) {
      // 初始化期间不会自动保存。等监听器更新请求标识后再保存合并的草稿。
      await nextTick();
      writePublishWorkspace("draft", JSON.stringify(draft.value));
      sessionStorage.removeItem("sau-publish-selection");
    }
    current.value = materials.value[0]?.id || null;
    const settings = await api<{
      publishTopicPresets: Record<string, string[]>;
      videoProcessing: Record<string, any>;
    }>("/settings");
    templateOptions.value = settings.publishTopicPresets;
    savedProcessingConfig.value = { ...settings.videoProcessing };
    try {
      const saved = JSON.parse(
        readPublishWorkspace(
          "processing-config",
          "sau-youtube-processing-config",
        ) || "null",
      );
      processingConfig.value =
        saved && typeof saved === "object" && !Array.isArray(saved)
          ? {
              ...settings.videoProcessing,
              ...saved,
              // Turning subtitles off globally must override an older per-task
              // cache entry that may still contain subtitleEnabled=true.
              ...(settings.videoProcessing.subtitleEnabled === false
                ? { subtitleEnabled: false }
                : {}),
            }
          : { ...settings.videoProcessing };
    } catch {
      processingConfig.value = { ...settings.videoProcessing };
    }
    if (route.query.favorite) {
      const favorite = await api<Favorite>(
        `/favorites/${Number(route.query.favorite)}`,
      );
      if (favorite.source === "other") {
        ElMessage.warning("此收藏暂不支持自动下载发布，请先导入本地视频");
      } else if (waiting.value) {
        ElMessage.warning(
          "当前分步流程尚未结束，请先完成或清空该流程，再从收藏发起发布",
        );
      } else if (
        !(draft.value.items.length || linkDraft.value.url.trim()) ||
        (await confirm(
          "用收藏视频替换当前未提交的发布草稿？已创建的任务不受影响。",
          "切换收藏视频",
        ))
      ) {
        flow.value = emptyFlow();
        flowTasks.value = [];
        draft.value.items = [];
        materials.value = [];
        current.value = null;
        sourceMode.value = favorite.source as "youtube" | "telegram";
        linkDraft.value = restoreYouTubeDraft(null);
        linkDraft.value.url = favorite.url;
        linkDraft.value.title = favorite.title;
      }
      await router.replace({
        query: { ...route.query, favorite: undefined, tab: undefined },
      });
    }
  });
  initializing.value = false;
  await pollFlow();
  flowTimer = setInterval(() => {
    void pollFlow();
  }, 1500);
});
onUnmounted(() => {
  clearInterval(flowTimer);
  stopProcessingResize?.();
  unregisterYouTubeRecovery?.();
});

function makeItem(m: Material): PublishItem {
  return {
    material_id: m.id,
    title: titleOf(m),
    description: m.video_description || "",
    tags: [],
    draft_only: false,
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
/**
 * 账号关联了主题标签：新勾选的账号把话题带进所选素材的文案。
 * 只做追加（去重、不覆盖手写内容），取消勾选不回收，避免误删用户自己加的话题。
 */
let appliedAccounts = new Set(draft.value.account_ids);
let autoTagBuffer: string[] = [];
let autoTagTimer: ReturnType<typeof setTimeout> | undefined;
watch(
  () => [...draft.value.account_ids],
  (ids) => {
    const added = ids.filter((id) => !appliedAccounts.has(id));
    appliedAccounts = new Set(ids);
    if (!added.length || !draft.value.items.length) return;
    const extra = [
      ...new Set(
        added.flatMap(
          (id) => state.accounts.find((a) => a.id === id)?.tags || [],
        ),
      ),
    ];
    const { count, tags } = appendTags(draft.value.items, extra);
    if (!count) return;
    // 连续勾选多个账号时只提示一次，避免消息条堆叠挡住页面
    autoTagBuffer.push(...tags);
    clearTimeout(autoTagTimer);
    autoTagTimer = setTimeout(() => {
      const merged = [...new Set(autoTagBuffer)];
      autoTagBuffer = [];
      ElMessage.success(`已带入话题 ${merged.map((t) => "#" + t).join(" ")}`);
    }, 400);
  },
);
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
    cover_landscape_id: null,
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
        readPublishWorkspace(
          "download-request",
          "sau-publish-download-request",
        ) || "null",
      );
      if (prior?.content === content && typeof prior.key === "string")
        key = prior.key;
    } catch {
      /* Discard a damaged request cache. */
    }
    writePublishWorkspace("download-request", JSON.stringify({ key, content }));
    const endpoint = `/${sourceMode.value}/downloads`;
    const result = await withPublishedWarning("下载", (allow_published) =>
      post<{ id: string }>(endpoint, {
        ...body,
        request_key: key,
        allow_published,
      }),
    );
    if (!result) return;
    flow.value.download = {
      id: result.id,
      title: linkDraft.value.title,
      description: linkDraft.value.description,
      tags: [...linkDraft.value.tags],
    };
    removePublishWorkspace("download-request");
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
function latestRetryDescendant(taskId: string, kind: Task["kind"]) {
  let current = state.tasks.find((task) => task.id === taskId);
  if (!current) return null;
  for (let depth = 0; depth < 32; depth++) {
    const child = state.tasks
      .filter((task) => task.parent_id === current!.id && task.kind === kind)
      .sort((a, b) =>
        String(b.created_at).localeCompare(String(a.created_at)),
      )[0];
    if (!child) break;
    current = child;
  }
  return current.id === taskId ? null : current;
}
async function pollFlow() {
  if (polling || initializing.value || busy.value) return;
  if (flow.value.download) {
    const latest = latestRetryDescendant(flow.value.download.id, "download");
    if (latest) {
      flow.value.download.id = latest.id;
      flowTasks.value = [];
      flowError.value = "";
    }
  }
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
              cover_landscape_id: null,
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
        cover_landscape_id: null,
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
      cover_landscape_id: null,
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
  const draftOnly = draft.value.draft_only && draftOnlyAvailable.value;
  if (
    !(await confirm(
      draftOnly
        ? `即将把 ${draft.value.items.length} 条视频填好文案并暂存到 ${selectedAccounts.value.length} 个账号（${draftTargets.value}）的草稿箱，请检查后到对应平台手动发布。`
        : `即将上传 ${draft.value.items.length} 条视频至 ${selectedAccounts.value.length} 个账号，共 ${expected.value} 条发布任务。请确认成片、封面与文案。`,
      draftOnly ? "确认暂存草稿" : "确认上传发布",
    ))
  )
    return;
  busy.value = true;
  try {
    await act(async () => {
      // 只提交后端认识的字段：草稿里还放着界面状态（如 draft_only），摊平会撞上 extra=forbid
      const body = {
        request_key: draft.value.request_key,
        account_ids: draft.value.account_ids,
        items: draft.value.items.map((item) => ({
          ...item,
          draft_only: draftOnly,
        })),
      };
      const batch = await post<Batch>("/publish-batches", body);
      ElMessage.success(
        draftOnly
          ? `已提交 ${batch.tasks.length} 条暂存任务`
          : `已提交 ${batch.tasks.length} 条上传任务`,
      );
      draft.value = emptyDraft();
      flow.value = emptyFlow();
      flowTasks.value = [];
      materials.value = [];
      current.value = null;
      removePublishWorkspace("draft");
      activeTab.value = "history";
      await refresh();
    });
  } finally {
    busy.value = false;
  }
}

async function submitAutomatic() {
  if (!canAutoSubmit.value) return;
  if (
    !(await confirm(
      `下载完成${flow.value.visual || flow.value.audio ? "并预处理成功" : ""}后，将自动上传至 ${selectedAccounts.value.length} 个账号。请确认文案和账号。`,
      "确认一步下载并上传",
    ))
  )
    return;
  busy.value = true;
  try {
    const body = {
      url: validLinkUrl.value,
      title: linkDraft.value.title.trim(),
      description: linkDraft.value.description,
      tags: [...linkDraft.value.tags],
      account_ids: [...draft.value.account_ids],
      preprocess: flow.value.visual,
      processing_config: flow.value.visual
        ? { ...processingConfig.value }
        : undefined,
      audio_edit: flow.value.audio,
      subtitles: false,
      workflow: "publish",
    };
    const content = JSON.stringify([sourceMode.value, body]);
    let key = crypto.randomUUID();
    try {
      const prior = JSON.parse(
        readPublishWorkspace("auto-request", "sau-publish-auto-request") ||
          "null",
      );
      if (prior?.content === content && typeof prior.key === "string")
        key = prior.key;
    } catch {
      /* Discard a damaged request cache. */
    }
    writePublishWorkspace("auto-request", JSON.stringify({ key, content }));
    const endpoint = `/${sourceMode.value}/downloads`;
    const result = await withPublishedWarning("下载", (allow_published) =>
      post<{ id: string }>(endpoint, {
        ...body,
        request_key: key,
        allow_published,
      }),
    );
    if (!result) return;
    removePublishWorkspace("auto-request");
    linkDraft.value = restoreYouTubeDraft(null);
    draft.value = emptyDraft();
    flow.value = emptyFlow();
    flowTasks.value = [];
    materials.value = [];
    current.value = null;
    activeTab.value = "history";
    ElMessage.success(
      "已创建下载任务，完成后自动上传发布，可在发布记录中查看进度",
    );
    await refresh();
  } catch (error) {
    ElMessage.error((error as Error).message);
  } finally {
    busy.value = false;
  }
}

async function fetchLinkTitle() {
  const url = validLinkUrl.value;
  if (!url || titleBusy.value) return;
  const generation = ++titleGeneration;
  const target = linkDraft.value;
  const existingTitle = target.title;
  titleBusy.value = "fetch";
  titleWarning.value = "";
  try {
    const result = await post<{
      original: string;
      translated: string;
      recommendations: string[];
      warning: string;
    }>(`/${sourceMode.value}/title-preview`, { url });
    if (generation !== titleGeneration || linkDraft.value !== target) return;
    originalTitle.value = result.original;
    translatedTitle.value = result.translated;
    recommendations.value = result.recommendations;
    recommendationsCollapsed.value = false;
    titleWarning.value = result.warning;
    if (target.title === existingTitle) {
      target.title = (result.translated || result.original).slice(0, 200);
      ElMessage.success("已填入视频标题");
    } else {
      ElMessage.success("已抓取标题，保留本次手动编辑");
    }
  } catch (error) {
    if (generation === titleGeneration && linkDraft.value === target)
      ElMessage.error(
        error instanceof Error ? error.message : "抓取标题失败，请重试",
      );
  } finally {
    if (generation === titleGeneration) titleBusy.value = "";
  }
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
  if (generation === titleGeneration) titleBusy.value = "";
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
    <el-button v-if="draft.items.length" size="small" @click="router.push({path:'/agent',query:{ids:draft.items.map(i=>i.material_id).join(',')}})">交给 AI</el-button>
    <el-button
      v-if="activeTab === 'compose'"
      size="small"
      :icon="Plus"
      @click="openNewPublishWorkspace"
      >新建发布标签</el-button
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
  <div
    v-else
    class="publish-layout workflow-layout"
    :class="{
      'processing-workspace': flow.step === 2 && !oneStep,
      'automatic-layout': oneStep,
      'fill-viewport': singlePanel && !waiting && !flowError,
    }"
    :style="flow.step === 2 && !oneStep ? processingWorkspaceStyle : undefined"
  >
    <div class="workflow-heading">
      <el-radio-group
        v-if="sourceMode !== 'local'"
        v-model="publishMode"
        aria-label="发布方式"
        :disabled="busy || waiting || initializing || flow.step !== 1"
        class="publish-mode-switch"
      >
        <el-radio-button value="staged">分步发布</el-radio-button>
        <el-radio-button value="automatic">一步下载并上传</el-radio-button>
      </el-radio-group>
      <p v-if="oneStep" class="muted small">
        下载及预处理完成后自动发布；选帧封面请用分步发布。
      </p>
      <el-steps
        v-else
        :active="flow.step - 1"
        finish-status="success"
        align-center
      >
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
      :class="{
        'youtube-source': sourceMode !== 'local',
        'single-step': flow.step === 1 && !oneStep,
      }"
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
            v-if="flow.step === 1 && sourceMode === 'local' && materials.length"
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
          <div class="link-input-row">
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
            <el-button
              type="primary"
              plain
              :loading="titleBusy === 'fetch'"
              :disabled="!validLinkUrl || !!titleBusy"
              @click="fetchLinkTitle"
              >抓取并优化标题</el-button
            >
          </div>
          <span v-if="linkDraft.url && !validLinkUrl" class="danger-text small"
            >请输入{{ linkName }}的{{
              sourceMode === "telegram" ? "公开频道消息" : "单条视频"
            }}链接</span
          >
          <el-input
            v-if="!oneStep"
            v-model="linkDraft.title"
            placeholder="为这条视频写一个标题"
            aria-label="预填发布标题"
            maxlength="200"
          />
          <div
            v-if="!oneStep && recommendations.length"
            class="title-recommendations"
          >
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
          <div v-if="!oneStep && titleWarning" class="title-warning small">
            {{ titleWarning }}
            <router-link to="/settings">前往设置</router-link>
          </div>
          <p v-if="!oneStep" class="muted small">
            下载完成后进入预处理，上传前可以预览并设置封面。
          </p>
        </div>
        <div v-else-if="!materials.length" class="compose-empty">
          <el-icon class="compose-empty-icon"><VideoPlay /></el-icon>
          <div class="compose-empty-body">
            <strong>还没有选择视频</strong>
            <span>从素材库一次选多条，或直接上传本地文件。</span>
            <ul class="compose-empty-meta">
              <li>可多选</li>
              <li>逐条编辑文案</li>
              <li>独立封面</li>
            </ul>
            <div class="compose-empty-actions">
              <el-button
                size="small"
                type="primary"
                :icon="FolderOpened"
                :disabled="importing || initializing"
                @click="openPicker"
                >选择素材</el-button
              >
              <el-button
                size="small"
                :icon="Upload"
                :disabled="importing || initializing"
                @click="fileInput?.click()"
                >上传本地视频</el-button
              >
            </div>
          </div>
        </div>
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
        v-if="flow.step === 2 || oneStep"
        class="panel compose-panel processing-step"
      >
        <div class="section-heading">
          <h2>预处理设置</h2>
          <span class="muted small">{{
            oneStep
              ? "下载后按本次设置处理"
              : `${flow.inputs.length} 条视频使用相同设置`
          }}</span>
        </div>
        <div :inert="waiting || busy" class="processing-body">
          <div class="processing-controls">
            <el-checkbox v-model="flow.visual">启用画面预处理</el-checkbox>
            <el-button
              v-if="flow.visual && !oneStep"
              text
              @click="processingConfig = { ...savedProcessingConfig }"
              >恢复全局参数</el-button
            >
            <el-button
              v-if="oneStep && flow.visual"
              size="small"
              @click="processingOpen = true"
              >画面参数</el-button
            >
            <MusicEditor
              v-if="oneStep"
              v-model="flow.audio"
              :preprocess="flow.visual"
              :processing-config="processingConfig"
            />
          </div>
          <ProcessingOptions
            v-if="flow.visual && !oneStep"
            v-model="processingConfig"
            :material-id="oneStep ? undefined : currentMaterial?.id"
            inline-preview
            @preview="processingPreview = $event"
            @preview-clear="processingPreview = ''"
          />
          <MusicEditor
            v-if="!oneStep"
            v-model="flow.audio"
            :material-id="oneStep ? undefined : currentMaterial?.id"
            :preprocess="flow.visual"
            :processing-config="processingConfig"
          />
        </div>
        <p v-if="!oneStep" class="muted small">
          处理会生成新视频，原片保留；处理成功后再从成片中选择封面。
        </p>
        <p
          v-if="!oneStep && currentMaterial?.has_subtitle"
          class="inline-warning small"
        >
          当前素材已经带有字幕。关闭自动字幕只会停止新增字幕，无法移除原视频中已经烧录的字幕，请改用未处理的原片。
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
        v-if="flow.step === 3 || oneStep"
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
            :title="
              a.tags?.length
                ? `勾选后自动带入：${a.tags.map((t) => '#' + t).join(' ')}`
                : undefined
            "
          >
            <el-checkbox
              :value="a.id"
              :disabled="a.status !== 1"
              :aria-label="a.userName"
              @click.stop
            /><PlatformLogo :platform="a.type" /><span
              class="account-option-name"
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
      <section
        v-if="flow.step === 3 || oneStep"
        class="panel compose-panel copy-panel"
      >
        <div class="section-heading">
          <div>
            <h2>{{ oneStep ? "发布文案" : "封面与文案" }}</h2>
            <span v-if="materials.length > 1" class="muted small"
              >选择素材可切换编辑</span
            >
          </div>
          <el-button
            v-if="!oneStep"
            size="small"
            :icon="Edit"
            :disabled="!materials.length"
            @click="bulkDialog = true"
            >批量填充</el-button
          >
        </div>
        <el-form v-if="currentItem" label-position="top" class="copy-form">
          <CoverPicker
            v-if="!oneStep && currentMaterial && currentUploadItem"
            :key="currentMaterial.id"
            v-model="currentUploadItem.cover_id"
            v-model:landscape="currentUploadItem.cover_landscape_id"
            :material-id="currentMaterial.id"
            :douyin="selectedAccounts.some((a) => a.type === 3)"
            @busy="coverBusy = $event"
          />
          <p v-if="includesTencent && hasCustomCover" class="danger-text small">
            视频号暂不支持自定义封面。请使用平台默认封面，或取消视频号账号。
          </p>
          <div class="copy-fields">
            <div class="copy-main">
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
                    @click="
                      recommendationsCollapsed = !recommendationsCollapsed
                    "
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
                <router-link to="/settings">前往设置</router-link>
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
                  :rows="2"
                  maxlength="5000"
                  placeholder="补充视频介绍，可不填写"
              /></el-form-item>
              <p v-if="includesTencent" class="muted small field-note">
                视频号使用标题与话题，不单独提交正文描述。
              </p>
            </div>
            <div class="copy-topics">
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
                  /></el-select></div
              ></el-form-item>
            </div>
          </div>
        </el-form>
        <div v-else class="inline-empty">
          选择素材后，在这里编辑标题、正文与话题。
        </div>
      </section>
    </div>
    <div
      v-if="flow.step === 2 && !oneStep && !waiting && !flowError"
      class="processing-resizer"
      role="separator"
      aria-label="调整处理设置和视频预览宽度"
      aria-orientation="vertical"
      tabindex="0"
      @pointerdown="startProcessingResize"
    ></div>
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
            :key="processingPreview || currentMaterial.id"
            :src="processingPreview || media(currentMaterial.id)"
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
        <p v-if="processingPreview" class="processing-preview-status">
          当前显示预处理后的前 10 秒预览
        </p>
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
      <section v-if="flow.step === 3 || oneStep" class="panel summary-panel">
        <h2>发布摘要</h2>
        <dl>
          <dt>发布方式</dt>
          <dd>{{ oneStep ? "一步下载并上传" : "确认后上传发布" }}</dd>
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
            {{
              oneStep
                ? flow.visual
                  ? "下载后自动处理"
                  : "不启用"
                : flow.visual
                  ? "已完成"
                  : "已跳过"
            }}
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
          {{
            oneStep
              ? "确认后自动下载并上传至所选账号。关闭或离开页面后任务仍会继续，可在发布记录中查看。"
              : "请检查成片和封面，确认后点击“上传发布”。多账号共用成片，每条视频保留自己的封面。"
          }}
        </div>
      </section>
    </aside>
    <div class="publish-footer">
      <div class="publish-footer-summary">
        <strong>{{
          flow.step === 3 || oneStep
            ? `${expected} 条发布任务`
            : `第 ${flow.step} 步 / 共 3 步`
        }}</strong><span class="muted small">{{
          flow.step === 3 || oneStep
            ? `${videoCount} 条视频 · ${selectedAccounts.length} 个账号`
            : "下载 → 预处理 → 上传"
        }}</span>
      </div>
      <div class="publish-footer-actions">
        <span v-if="blockedReason" class="publish-blocked">{{
          blockedReason
        }}</span>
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
        <template v-if="oneStep">
          <el-button
            type="primary"
            size="large"
            :icon="Promotion"
            :loading="busy"
            :disabled="!canAutoSubmit"
            @click="submitAutomatic"
            >下载并上传发布</el-button
          >
        </template>
        <template v-else-if="flow.step === 1">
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
          <el-tooltip
            v-if="draftOnlyAvailable"
            placement="top"
            content="填好标题、正文和封面后只点「存草稿」，内容留在平台草稿箱，由你检查后自己点发布"
          >
            <el-checkbox v-model="draft.draft_only" :disabled="busy"
              >只暂存草稿</el-checkbox
            >
          </el-tooltip>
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
            >{{
              draft.draft_only && draftOnlyAvailable ? "暂存草稿" : "上传发布"
            }}</el-button
          >
        </template>
      </div>
    </div>
  </div>
  <el-drawer
    v-model="processingOpen"
    title="本次画面预处理"
    size="min(680px, 96vw)"
    append-to-body
    destroy-on-close
  >
    <ProcessingOptions v-if="oneStep" v-model="processingConfig" />
    <template #footer>
      <el-button @click="processingConfig = { ...savedProcessingConfig }"
        >恢复全局参数</el-button
      >
      <el-button type="primary" @click="processingOpen = false"
        >完成设置</el-button
      >
    </template>
  </el-drawer>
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
  padding-bottom: 54px;
  gap: 8px;
}
/* 预处理步骤使用可调的左右工作区，右侧视频预览保留更大的画面。 */
.workflow-layout.processing-workspace {
  grid-template-columns:
    minmax(320px, var(--processing-left, 66.6667%))
    10px
    minmax(360px, 1fr);
}
.workflow-layout.processing-workspace > .publish-editor {
  grid-column: 1;
  grid-row: 2;
  min-width: 0;
}
.workflow-layout.processing-workspace > .processing-resizer {
  grid-column: 2;
  grid-row: 2;
}
.workflow-layout.processing-workspace > .publish-preview {
  grid-column: 3;
  grid-row: 2;
  min-width: 0;
  align-self: stretch;
}
.processing-resizer {
  width: 10px;
  min-height: 220px;
  border-radius: 999px;
  cursor: col-resize;
  touch-action: none;
  transition: background-color 0.15s ease;
}
.processing-resizer::after {
  content: "";
  display: block;
  width: 2px;
  height: 100%;
  margin: 0 auto;
  border-radius: 999px;
  background: var(--line-2);
}
.processing-resizer:hover,
.processing-resizer:focus-visible {
  background: color-mix(in srgb, var(--brand) 12%, transparent);
  outline: none;
}
.processing-resizer:hover::after,
.processing-resizer:focus-visible::after {
  background: var(--brand);
}
.workflow-layout.processing-workspace .publish-preview,
.workflow-layout.processing-workspace .preview-panel {
  min-height: 0;
}
.workflow-layout.processing-workspace .preview-panel {
  height: 100%;
  display: flex;
  flex-direction: column;
}
.workflow-layout.processing-workspace .preview-stage {
  flex: 1 1 auto;
  min-height: 300px;
  max-height: none;
  aspect-ratio: auto;
}
.workflow-layout.processing-workspace .preview-copy {
  flex: none;
}
.processing-preview-status {
  margin: 4px 10px 0;
  color: var(--brand);
  font-size: var(--fs-1);
}
body.is-resizing-processing {
  cursor: col-resize;
  user-select: none;
}
/* One panel in this step: stretch it to the viewport so no dead band appears. */
.workflow-layout.fill-viewport {
  grid-template-rows: auto minmax(0, 1fr) auto;
  align-content: stretch;
  align-items: stretch;
  overflow: hidden;
  padding-bottom: 0;
}
.workflow-layout.fill-viewport > .workflow-heading,
.workflow-layout.fill-viewport > .workflow-status {
  grid-column: 1 / -1;
}
.workflow-layout.fill-viewport > .publish-editor {
  grid-row: 2;
  align-items: stretch;
  min-height: 0;
  overflow: hidden;
  grid-template-rows: minmax(0, 1fr);
}
.workflow-layout.fill-viewport > .publish-preview {
  grid-row: 2;
  align-self: stretch;
  justify-content: center;
  align-content: center;
}
.workflow-layout.fill-viewport .compose-panel {
  min-height: 0;
}
.workflow-layout.fill-viewport .compose-empty {
  flex: 0 0 auto;
  width: min(100% - 16px, 420px);
  margin: auto;
  padding: var(--space-5) var(--space-4);
}
.workflow-layout.fill-viewport .preview-stage {
  flex: 1;
  min-height: 160px;
  max-height: none;
  aspect-ratio: auto;
}
.workflow-layout .publish-editor {
  display: grid;
  grid-template-columns: 230px minmax(0, 1fr);
  grid-template-rows: none;
  align-items: start;
  grid-column: 1;
  grid-row: auto;
  min-width: 0;
  overflow: visible;
  gap: 8px;
}
.workflow-layout .compose-panel {
  grid-column: auto;
  grid-row: auto;
  overflow: visible;
  flex: none;
}
.workflow-layout.fill-viewport .processing-step {
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.workflow-layout.fill-viewport .processing-step .processing-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding-bottom: 12px;
}
.workflow-layout .material-panel,
.workflow-layout .processing-step {
  grid-column: 1 / -1;
}
.workflow-layout .accounts-panel {
  grid-column: 1;
}
.workflow-layout .copy-panel {
  grid-column: 2;
}
.workflow-layout .copy-form {
  overflow: visible;
  flex: none;
  padding: 8px 10px;
}
.workflow-layout .section-heading {
  min-height: 30px;
  padding: 4px 10px;
}
.workflow-layout .copy-form :deep(.el-form-item) {
  margin-bottom: 8px;
}
.workflow-layout .copy-form :deep(.el-form-item__label) {
  margin-bottom: 4px;
  line-height: 18px;
}
.workflow-layout .title-tools {
  margin-bottom: 4px;
}
.workflow-layout .accounts-panel .platform-filters {
  margin: 4px 8px;
}
.workflow-layout .platform-filters button {
  padding: 3px 6px;
}
.workflow-layout .account-options {
  grid-template-columns: minmax(0, 1fr);
  gap: 4px;
  overflow: visible;
  padding: 0 8px 8px;
}
.workflow-layout .account-option {
  min-height: 30px;
  padding: 4px 7px;
}
/* 账号栏只有 230px，名称与平台信息并排会把两边都挤成省略号，改成上下两行 */
.workflow-layout .account-options .account-option-name {
  flex-direction: column;
  align-items: flex-start;
  gap: 0;
}
.workflow-layout .account-options .account-option-name strong {
  width: 100%;
}
.workflow-layout .account-options .account-option-name small {
  margin-top: 1px;
  line-height: 1.25;
}
.workflow-layout .account-option .platform-avatar {
  width: 22px;
  height: 22px;
}
.account-option.invalid :deep(.el-checkbox__inner)::after {
  content: "×";
  display: grid;
  place-items: center;
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  border: 0;
  transform: none;
  color: #a8b0bc;
  font-size: 14px;
  line-height: 1;
}
.automatic-layout .material-panel {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
}
.automatic-layout .material-panel > .section-heading {
  border-bottom: 0;
  background: none;
}
.automatic-layout .source-switch {
  justify-self: end;
  width: min(100%, 390px);
  margin: 4px 8px;
}
.automatic-layout .source-switch button {
  padding: 5px 10px;
}
.automatic-layout .youtube-source-form,
.automatic-layout .publish-import-progress {
  grid-column: 1 / -1;
  padding: 4px 10px 8px;
}
.automatic-layout .youtube-source-form > p {
  margin: 0;
}
.automatic-layout .processing-step {
  display: flex;
  flex-direction: row;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 16px;
  padding: 6px 10px;
}
.automatic-layout .processing-step > .section-heading {
  min-height: 28px;
  padding: 0;
  background: none;
  border: 0;
}
.automatic-layout .processing-body {
  flex: 1;
  min-width: 0;
}
.automatic-layout .processing-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
}
.automatic-layout .processing-controls :deep(.el-checkbox) {
  height: 28px;
  margin: 0;
}
.automatic-layout .processing-controls :deep(.music-edit-row) {
  flex: 1;
  min-width: 200px;
  padding: 0;
  border: 0;
}
.workflow-layout .publish-preview {
  gap: 8px;
}
.workflow-layout .preview-panel {
  flex: none;
}
.workflow-layout.fill-viewport .preview-panel {
  flex: 0 0 auto;
  min-height: 0;
}
.workflow-layout.fill-viewport .preview-copy {
  flex: none;
}
.workflow-layout.fill-viewport .preview-stage {
  flex: 0 0 auto;
  min-height: 120px;
  max-height: 200px;
  aspect-ratio: 16 / 10;
}
.workflow-layout .preview-stage {
  max-height: 140px;
  aspect-ratio: 16 / 9;
  margin: 6px 8px 0;
}
.workflow-layout .preview-copy {
  min-height: 0;
  padding: 6px 10px;
}
.workflow-layout .preview-copy p {
  margin: 3px 0;
}
.workflow-layout .summary-panel {
  padding: 8px 10px;
}
.workflow-layout .summary-panel dl {
  gap: 5px;
  margin: 8px 0;
}
.link-input-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.link-input-row .el-input {
  flex: 1;
  min-width: 0;
}
.link-input-row .el-button {
  flex: none;
  margin: 0;
}
.copy-fields {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(220px, 2fr);
  gap: 20px;
}
.copy-main,
.copy-topics {
  min-width: 0;
}
.copy-topics .tags-row {
  grid-template-columns: minmax(0, 1fr);
}
.copy-topics .tags-row .el-select:last-child {
  max-width: none;
}
@media (max-width: 1100px) {
  .workflow-layout .publish-editor {
    grid-template-columns: 195px minmax(0, 1fr);
  }
  .copy-fields {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }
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
  padding: 6px 14px;
}
/* In the single-panel layout the footer belongs to the grid, not the viewport. */
.workflow-layout.fill-viewport .publish-footer {
  position: static;
  left: auto;
  right: auto;
  bottom: auto;
  grid-row: 3;
  grid-column: 1 / -1;
  z-index: auto;
}
.workflow-layout .publish-footer > div {
  flex-wrap: wrap;
  gap: 8px;
}
@media (max-width: 780px) {
  .workflow-layout.processing-workspace {
    display: flex;
  }
  .processing-workspace .processing-resizer {
    display: none;
  }
  .workflow-layout.processing-workspace .preview-stage {
    min-height: 220px;
  }
  .workflow-layout .publish-editor {
    display: flex;
    flex-direction: column;
    /* 桌面网格用 align-items: start，切回纵向后必须拉伸，否则面板按长标题撑宽、页面横向溢出 */
    align-items: stretch;
  }
  .automatic-layout .material-panel {
    display: flex;
    align-items: stretch;
  }
  .automatic-layout .source-switch {
    width: auto;
    align-self: stretch;
  }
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
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  padding: 0 0 4px;
}
.workflow-heading > p {
  margin: 0;
}
.workflow-heading :deep(.el-steps) {
  flex: 1;
  min-width: min(100%, 420px);
}
.workflow-heading :deep(.el-step__main) {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-width: 0;
}
.workflow-heading :deep(.el-step__title) {
  flex: none;
  line-height: 24px;
  white-space: nowrap;
}
.workflow-heading :deep(.el-step__description) {
  min-width: 0;
  margin: 0;
  padding: 0;
  line-height: 24px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.workflow-status {
  padding: 20px;
}
.workflow-task {
  padding: 8px 0;
  border-bottom: 1px solid #eef0f4;
}
.workflow-layout .processing-step {
  padding: 12px;
  min-width: 0;
  width: 100%;
  max-width: 100%;
  box-sizing: border-box;
}
.automatic-layout .processing-step {
  padding: 6px 10px;
}
.processing-step :deep(.processing-options) {
  margin-top: 8px;
}

/* 预处理工作区的右侧视频随面板拉伸，避免只占固定的 200px 高度。 */
.workflow-layout.processing-workspace {
  grid-template-columns:
    minmax(320px, var(--processing-left, 66.6667%))
    10px
    minmax(360px, 1fr);
}
.workflow-layout.processing-workspace .preview-panel {
  height: 100%;
  min-height: 0;
  flex: 1 1 auto;
}
.workflow-layout.processing-workspace > .publish-preview {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}
.workflow-layout.processing-workspace .preview-stage,
.workflow-layout.fill-viewport.processing-workspace .preview-stage {
  flex: 1 1 auto;
  min-height: 0;
  max-height: none;
  aspect-ratio: auto;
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
