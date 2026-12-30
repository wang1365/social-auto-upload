<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Film, FolderOpened, Upload } from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import { api, media, post, upload, type Material } from "../api";
import type { AudioEdit } from "../audio-edit";
import { act, isActive, refresh, state, titleOf } from "../state";
import MaterialBrowser from "../components/MaterialBrowser.vue";
import MusicEditor from "../components/MusicEditor.vue";
import ProcessingOptions from "../components/ProcessingOptions.vue";
import TaskTable from "../components/TaskTable.vue";

const route = useRoute(),
  router = useRouter();
const tab = ref("new");
const picker = ref(false),
  busy = ref(false),
  importing = ref(false);
const percent = ref(0),
  loaded = ref(false),
  loadingMaterial = ref(false);
const input = ref<HTMLInputElement>();
const selected = ref<Material | null>(null);
const visual = ref(route.query.mode !== "music");
const config = ref<Record<string, any>>({});
const savedConfig = ref<Record<string, any>>({});
const audioEdit = ref<AudioEdit | null>(null);
const tasks = computed(() =>
  state.tasks.filter((task) => task.kind === "processing"),
);
const activeCount = computed(() => tasks.value.filter(isActive).length);
const canSubmit = computed(
  () =>
    loaded.value &&
    selected.value &&
    !loadingMaterial.value &&
    !importing.value &&
    (visual.value || audioEdit.value),
);
let materialRevision = 0;

onMounted(() =>
  act(async () => {
    const settings = await api<{ videoProcessing: Record<string, any> }>(
      "/settings",
    );
    savedConfig.value = structuredClone(settings.videoProcessing);
    config.value = structuredClone(settings.videoProcessing);
    loaded.value = true;
  }),
);
watch(
  () => [route.query.material, route.query.mode],
  async () => {
    const generation = ++materialRevision;
    visual.value = route.query.mode !== "music";
    audioEdit.value = null;
    if (!route.query.material) {
      selected.value = null;
      loadingMaterial.value = false;
      return;
    }
    const id = Number(route.query.material);
    selected.value = null;
    loadingMaterial.value = false;
    if (!Number.isSafeInteger(id) || id <= 0) {
      ElMessage.warning("视频素材编号无效，请重新选择视频");
      return;
    }
    loadingMaterial.value = true;
    await act(async () => {
      const row = await api<Material>(`/materials/${id}`);
      if (generation === materialRevision) selected.value = row;
    });
    if (generation === materialRevision) loadingMaterial.value = false;
  },
  { immediate: true },
);

async function choose(row: Material) {
  picker.value = false;
  tab.value = "new";
  await router.replace({
    path: "/processing",
    query: {
      material: String(row.id),
      mode: visual.value ? "process" : "music",
    },
  });
}
async function importFile(file?: File) {
  if (!file || importing.value || busy.value) return;
  importing.value = true;
  percent.value = 0;
  try {
    await act(async () => {
      const rows = await upload([file], (value) => (percent.value = value));
      if (rows[0]) {
        await choose(rows[0]);
        await refresh();
        ElMessage.success("视频已导入，可以配置处理参数");
      }
    });
  } finally {
    importing.value = false;
    if (input.value) input.value.value = "";
  }
}
async function submit() {
  if (!canSubmit.value || busy.value) return;
  busy.value = true;
  try {
    await act(async () => {
      await post<{ id: string }>("/processing", {
        material_id: selected.value!.id,
        preprocess: visual.value,
        processing_config: visual.value ? config.value : undefined,
        audio_edit: audioEdit.value,
      });
      tab.value = "history";
      await refresh();
      ElMessage.success("已创建处理任务，完成后新视频会进入素材库");
    });
  } finally {
    busy.value = false;
  }
}
function restoreConfig() {
  config.value = JSON.parse(JSON.stringify(savedConfig.value));
}
</script>

<template>
  <div class="page-heading">
    <div>
      <h1>视频处理</h1>
      <p>去水印、添加 Logo、调整画面与配乐，处理后生成新视频。</p>
    </div>
    <div class="heading-actions">
      <el-button v-if="selected" @click="router.push({path:'/agent',query:{ids:selected.id}})">交给 AI</el-button>
      <el-button
        :icon="Upload"
        :loading="importing"
        :disabled="busy"
        @click="input?.click()"
        >导入视频</el-button
      >
      <el-button
        v-if="tab === 'new'"
        type="primary"
        :icon="Film"
        :loading="busy"
        :disabled="!canSubmit"
        @click="submit"
        >生成新素材</el-button
      >
      <el-button v-else type="primary" @click="tab = 'new'">新建处理</el-button>
    </div>
  </div>
  <input
    ref="input"
    type="file"
    hidden
    accept=".mp4,.mov,.mkv,.avi,.m4v,.webm,.flv,.wmv"
    aria-label="导入待处理视频"
    @change="importFile(($event.target as HTMLInputElement).files?.[0])"
  />
  <div class="page-tabs">
    <button :class="{ active: tab === 'new' }" @click="tab = 'new'">
      新建处理
    </button>
    <button :class="{ active: tab === 'history' }" @click="tab = 'history'">
      处理记录<span class="tab-count">{{ tasks.length }}</span>
    </button>
    <span v-if="activeCount" class="muted small processing-active"
      >{{ activeCount }} 个任务正在处理</span
    >
  </div>
  <el-progress
    v-if="importing"
    :percentage="percent"
    :format="(value: number) => (value === 100 ? '正在整理视频…' : value + '%')"
  />
  <div v-if="tab === 'new'" class="processor-grid">
    <section class="panel processor-panel" aria-label="待处理视频">
      <div class="section-heading">
        <h2>待处理视频</h2>
        <el-button
          size="small"
          text
          :disabled="busy || importing"
          @click="picker = true"
          >{{ selected ? "更换视频" : "选择视频" }}</el-button
        >
      </div>
      <div v-loading="loadingMaterial" class="processor-source">
        <template v-if="selected">
          <video
            :key="selected.id"
            :src="media(selected.id)"
            controls
            preload="metadata"
            playsinline
            class="processor-video"
          />
          <h3 class="processor-title">{{ titleOf(selected) }}</h3>
          <p class="muted small processor-filename">{{ selected.filename }}</p>
          <p class="muted small">
            {{ selected.video_resolution || "视频素材" }} ·
            {{ selected.filesize?.toFixed(1) || "0" }} MB
          </p>
          <div class="processor-music">
            <MusicEditor
              v-model="audioEdit"
              :material-id="selected.id"
              :preprocess="visual"
              :processing-config="config"
            />
          </div>
          <p class="info-box">
            处理完成后保留原视频，生成的新视频可在素材库预览和发布。
          </p>
        </template>
        <div v-else class="processor-empty">
          <el-icon><FolderOpened /></el-icon><strong>选择需要处理的视频</strong>
          <p class="muted small">从素材库选择，或导入本地视频。</p>
          <el-button type="primary" plain @click="picker = true"
            >从素材库选择</el-button
          >
        </div>
      </div>
    </section>
    <section class="panel processor-panel" aria-label="处理参数">
      <div class="section-heading">
        <h2>处理参数</h2>
        <el-button
          text
          size="small"
          :disabled="!loaded || busy"
          @click="restoreConfig"
          >使用全局参数</el-button
        >
      </div>
      <div v-loading="!loaded" class="processor-parameters">
        <div class="processor-visual-switch">
          <div>
            <strong>画面预处理</strong>
            <p class="muted small">片头与片尾裁剪、去水印、Logo 水印、变速、滤镜等</p>
          </div>
          <el-switch v-model="visual" aria-label="画面预处理" />
        </div>
        <ProcessingOptions
          v-if="visual && loaded"
          v-model="config"
          :material-id="selected?.id"
        />
        <p v-else-if="loaded" class="info-box">
          画面预处理已关闭。可在左侧添加背景音乐，仅处理音轨。
        </p>
      </div>
    </section>
  </div>
  <section v-else class="panel" aria-label="视频处理记录">
    <TaskTable :tasks="tasks" />
  </section>
  <el-dialog
    v-model="picker"
    title="选择待处理视频"
    width="min(900px,94vw)"
    destroy-on-close
  >
    <MaterialBrowser compact :selectable="false"
      ><template #actions="{ row }"
        ><el-button link type="primary" @click="choose(row)"
          >选择此视频</el-button
        ></template
      ></MaterialBrowser
    >
    <template #footer
      ><el-button @click="picker = false">取消</el-button></template
    >
  </el-dialog>
</template>

<style scoped>
.processor-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(260px, 0.72fr) minmax(380px, 1.45fr);
  gap: var(--space-3);
}
.processor-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}
.processor-source,
.processor-parameters {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: var(--space-3) var(--space-4);
}
.processor-video {
  width: 100%;
  max-height: 240px;
  display: block;
  border-radius: var(--radius-md);
  background: #17253a;
}
.processor-title {
  font-size: var(--fs-3);
  margin: var(--space-3) 0 var(--space-1);
  overflow-wrap: anywhere;
}
.processor-filename {
  overflow-wrap: anywhere;
  margin-bottom: var(--space-1);
}
.processor-music {
  margin: var(--space-4) 0 var(--space-2);
}
.processor-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  height: 100%;
  min-height: 320px;
  text-align: center;
}
.processor-empty > .el-icon {
  color: var(--text-4);
  font-size: 40px;
}
.processor-empty strong {
  color: var(--text-1);
  font-size: var(--fs-3);
}
.processor-visual-switch {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  margin-bottom: 12px;
}
.processor-visual-switch strong {
  font-size: 13px;
}
.processor-visual-switch p {
  margin-top: 4px;
}
.processing-active {
  margin-left: auto;
  align-self: center;
}
@media (max-width: 1000px) {
  .processor-grid {
    display: flex;
    flex-direction: column;
    overflow: auto;
  }
  .processor-panel {
    flex-shrink: 0;
    overflow: visible;
  }
  .processor-source,
  .processor-parameters {
    overflow: visible;
  }
  .processor-empty {
    min-height: 190px;
  }
}
@media (max-width: 600px) {
  .page-heading {
    flex-wrap: wrap;
    gap: 12px;
  }
  .heading-actions {
    width: 100%;
    justify-content: flex-end;
    gap: 8px;
  }
  .processor-source,
  .processor-parameters {
    padding: 14px;
  }
  .processing-active {
    display: none;
  }
}
</style>
