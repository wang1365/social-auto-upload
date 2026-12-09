<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { Plus, Download, VideoPlay } from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import { api, post } from "../api";
import MusicEditor from "../components/MusicEditor.vue";
import type { AudioEdit } from "../audio-edit";
import ProcessingOptions from "../components/ProcessingOptions.vue";
import { withPublishedWarning } from "../published-warning";
import {
  act,
  date,
  drawerTask,
  previewMaterial,
  refresh,
  state,
  titleOf,
} from "../state";
import TaskTable from "../components/TaskTable.vue";
const dialog = ref(false),
  url = ref(""),
  busy = ref(false);
const tab = ref("tasks");
const preprocess = ref(false);
const audioEdit = ref<AudioEdit | null>(null);
const processingDialog = ref(false);
const processingConfig = ref<Record<string, any>>({});
onMounted(() =>
  act(async () => {
    const settings = await api<{ videoProcessing: Record<string, any> }>(
      "/settings",
    );
    processingConfig.value = { ...settings.videoProcessing };
  }),
);
const tasks = computed(() => state.tasks.filter((t) => t.kind === "download"));
function openDownload() {
  dialog.value = true;
}
const history = computed(() => {
  const known = new Set(state.tasks.map((t) => Number(t.result.materialId)));
  return state.materials.filter(
    (m) => m.source_type === "youtube" && !known.has(m.id),
  );
});
async function submit() {
  if (busy.value) return;
  if (!url.value.trim()) {
    ElMessage.warning("请先输入视频链接");
    return;
  }
  busy.value = true;
  await act(async () => {
    const body = {
      url: url.value,
      subtitles: false,
      preprocess: preprocess.value,
      audio_edit: audioEdit.value,
      processing_config: preprocess.value ? processingConfig.value : undefined,
    };
    const result = await withPublishedWarning("下载", (allow_published) =>
      post<{ id: string }>("/downloads", { ...body, allow_published }),
    );
    if (!result) return;
    dialog.value = false;
    url.value = "";
    drawerTask.value = result.id;
    await refresh();
  });
  busy.value = false;
}
</script>

<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">视频下载</div>
      <h1>下载中心</h1>
      <p>下载视频，完成后进入素材库。</p>
    </div>
    <el-button type="primary" :icon="Plus" @click="openDownload"
      >新建下载</el-button
    >
  </div>
  <div class="info-strip">
    <el-icon><Download /></el-icon
    ><span>支持单条 YouTube 视频下载，完成后自动进入素材库。</span
    ><router-link to="/settings">下载与处理设置 →</router-link>
  </div>
  <div class="page-tabs">
    <button :class="{ active: tab === 'tasks' }" @click="tab = 'tasks'">
      下载任务<span class="tab-count">{{ tasks.length }}</span>
    </button>
    <button :class="{ active: tab === 'history' }" @click="tab = 'history'">
      历史素材<span class="tab-count">{{ history.length }}</span>
    </button>
  </div>
  <section v-if="tab === 'tasks'" class="panel">
    <TaskTable :tasks="tasks" />
  </section>
  <section v-else class="panel">
    <div class="section-heading">
      <div>
        <h2>历史下载素材</h2>
        <span class="muted small">来自已有素材记录，无历史运行日志</span>
      </div>
      <router-link to="/materials" class="small">查看全部素材 →</router-link>
    </div>
    <el-table :data="history" height="100%" empty-text="暂无历史下载素材"
      ><el-table-column label="视频" min-width="280"
        ><template #default="{ row }"
          ><button class="text-link" @click="previewMaterial = row">
            {{ titleOf(row) }}
          </button></template
        ></el-table-column
      ><el-table-column label="下载时间" width="150"
        ><template #default="{ row }">{{
          date(row.upload_time)
        }}</template></el-table-column
      ><el-table-column label="操作" width="100"
        ><template #default="{ row }"
          ><el-button link type="primary" @click="previewMaterial = row"
            >预览</el-button
          ></template
        ></el-table-column
      ></el-table
    >
  </section>
  <el-dialog v-model="dialog" title="新建视频下载" width="540px"
    ><el-form label-position="top" @submit.prevent="submit"
      ><el-form-item label="视频链接" required
        ><el-input
          v-model="url"
          placeholder="粘贴 YouTube 单条视频链接"
          clearable
          @keyup.enter="submit"
      /></el-form-item>
      <div class="source-options">
        <el-checkbox v-model="preprocess">下载后预处理</el-checkbox>
        <el-button
          v-if="preprocess"
          size="small"
          @click="processingDialog = true"
          >配置本次预处理参数</el-button
        >
      </div>
      <MusicEditor
        v-model="audioEdit"
        :preprocess="preprocess"
        :processing-config="processingConfig"
      />
      <div class="info-box">
        下载使用设置中的代理与登录凭据。预处理可按本次任务单独配置，原视频始终保留。
      </div></el-form
    ><template #footer
      ><el-button @click="dialog = false">取消</el-button
      ><el-button type="primary" :loading="busy" @click="submit"
        >开始下载</el-button
      ></template
    ></el-dialog
  >
  <el-dialog
    v-model="processingDialog"
    title="本次下载预处理参数"
    width="min(680px, 94vw)"
  >
    <ProcessingOptions v-model="processingConfig" />
    <template #footer
      ><el-button type="primary" @click="processingDialog = false"
        >完成配置</el-button
      ></template
    >
  </el-dialog>
</template>
