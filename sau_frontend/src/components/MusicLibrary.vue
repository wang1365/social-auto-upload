<script setup lang="ts">
import { ref, onMounted, watch, computed } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, post, prefix } from "../api";
import {
  act,
  confirm,
  drawerTask,
  duration,
  state,
  refresh,
  isActive,
} from "../state";
import type { AudioAsset } from "../audio-edit";
import TaskTable from "./TaskTable.vue";
const props = defineProps<{ selecting?: boolean; selectedId?: number }>();
const emit = defineEmits<{ choose: [asset: AudioAsset] }>();
const rows = ref<AudioAsset[]>([]),
  total = ref(0),
  page = ref(1),
  query = ref("");
const source = ref("");
const busy = ref(false),
  dialog = ref(false),
  url = ref(""),
  allowPreview = ref(false);
const input = ref<HTMLInputElement>(),
  playing = ref<number | null>(null);
const tab = ref("library");
const tasks = computed(() =>
  state.tasks.filter((t) => t.kind === "audio_import"),
);
async function load() {
  const result = await api<{ items: AudioAsset[]; total: number }>(
    `/audio?q=${encodeURIComponent(query.value)}&source=${source.value}&page=${page.value}`,
  );
  rows.value = result.items;
  total.value = result.total;
}
onMounted(() => act(load));
watch([query, source], () => {
  if (page.value !== 1) page.value = 1;
  else void act(load);
});
watch(page, () => act(load));
watch(
  () => tasks.value.map((t) => t.id + t.status).join(),
  () => act(load),
);
async function upload(files: File[]) {
  if (!files.length) return;
  busy.value = true;
  await act(async () => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    await api("/audio", { method: "POST", body: form });
    await load();
    ElMessage.success("音乐已导入");
  });
  busy.value = false;
  if (input.value) input.value.value = "";
}
async function importUrl() {
  busy.value = true;
  await act(async () => {
    const result = await post<{ id: string }>("/audio/imports", {
      url: url.value,
      allow_preview: allowPreview.value,
    });
    dialog.value = false;
    url.value = "";
    drawerTask.value = result.id;
    await refresh();
    ElMessage.success("已开始导入，可在导入任务查看进度");
  });
  busy.value = false;
}
async function rename(row: AudioAsset) {
  try {
    const result = await ElMessageBox.prompt("输入音乐名称", "重命名", {
      inputValue: row.name,
      inputValidator: (value) => !!value?.trim() || "名称不能为空",
    });
    await act(async () => {
      await api(`/audio/${row.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name: result.value }),
      });
      await load();
    });
  } catch {
    /* User dismissed the prompt. */
  }
}
async function remove(row: AudioAsset) {
  if (
    !(await confirm(
      "删除这首音乐及本机文件？已生成的视频不受影响。",
      "删除音乐",
    ))
  )
    return;
  await act(async () => {
    await api(`/audio/${row.id}`, { method: "DELETE" });
    if (playing.value === row.id) playing.value = null;
    await load();
  });
}
const sources: Record<string, string> = {
  local: "本地文件",
  direct: "音频链接",
  youtube: "YouTube",
  qqmusic: "QQ 音乐",
};
</script>
<template>
  <div class="music-library">
    <div class="filter-bar music-tools">
      <el-input
        v-model="query"
        placeholder="搜索音乐名称或歌手"
        clearable
        style="max-width: 260px"
        aria-label="搜索音乐"
      />
      <el-select
        v-model="source"
        aria-label="筛选音乐来源"
        placeholder="全部来源"
        style="width: 130px"
      >
        <el-option label="全部来源" value="" />
        <el-option
          v-for="(label, value) in sources"
          :key="value"
          :label="label"
          :value="value"
        />
      </el-select>
      <el-button :loading="busy" @click="input?.click()">导入音乐</el-button>
      <el-button @click="dialog = true">从链接导入</el-button>
      <el-button text @click="load">刷新</el-button>
    </div>
    <input
      ref="input"
      type="file"
      accept=".mp3,.wav,.m4a,.aac,.flac,.ogg,.opus,.mp4"
      multiple
      hidden
      @change="
        upload(Array.from(($event.target as HTMLInputElement).files || []))
      "
    />
    <p class="muted small field-hint">
      支持音频文件和 MP4，单文件不超过 500 MB；MP4 将自动提取音轨。
    </p>
    <div v-if="!selecting" class="table-tabs">
      <button :class="{ active: tab === 'library' }" @click="tab = 'library'">
        音乐库 · {{ total }}
      </button>
      <button :class="{ active: tab === 'tasks' }" @click="tab = 'tasks'">
        导入任务 · {{ tasks.filter(isActive).length }} 进行中
      </button>
    </div>
    <TaskTable v-if="tab === 'tasks'" :tasks="tasks" />
    <template v-else>
      <el-table
        :data="rows"
        height="100%"
        :empty-text="
          query || source
            ? '没有匹配的音乐，请调整搜索或来源筛选'
            : '暂无音乐，导入本地文件或粘贴音乐链接即可开始'
        "
      >
        <el-table-column label="音乐" min-width="170"
          ><template #default="{ row }"
            ><strong>{{ row.name }}</strong>
            <div class="muted small">
              {{ row.artist || "—" }}
              <span v-if="row.is_preview" class="danger-text">· 试听片段</span>
            </div></template
          ></el-table-column
        >
        <el-table-column label="时长" width="85"
          ><template #default="{ row }">{{
            duration(row.duration)
          }}</template></el-table-column
        >
        <el-table-column v-if="!selecting" label="来源" width="110"
          ><template #default="{ row }">{{
            sources[row.source] || row.source
          }}</template></el-table-column
        >
        <el-table-column label="操作" :width="selecting ? 140 : 200"
          ><template #default="{ row }">
            <el-button
              link
              type="primary"
              @click="playing = playing === row.id ? null : row.id"
              >{{ playing === row.id ? "停止" : "试听" }}</el-button
            >
            <el-button
              v-if="selecting"
              link
              type="primary"
              @click="emit('choose', row)"
              >{{ selectedId === row.id ? "已选择" : "选择" }}</el-button
            >
            <template v-else
              ><el-button link @click="rename(row)">重命名</el-button
              ><el-button link type="danger" @click="remove(row)"
                >删除</el-button
              ></template
            >
          </template></el-table-column
        >
      </el-table>
      <audio
        v-if="playing"
        :key="playing"
        :src="`${prefix}/audio/${playing}/stream`"
        controls
        autoplay
        class="music-player"
      />
      <div class="pagination">
        <el-pagination
          v-model:current-page="page"
          :page-size="30"
          :total="total"
          layout="prev, pager, next, total"
        />
      </div>
    </template>
    <el-dialog
      v-model="dialog"
      title="从链接导入音乐"
      width="min(560px,94vw)"
      append-to-body
    >
      <el-input
        v-model="url"
        placeholder="音频直链、YouTube 视频或 QQ 音乐单曲分享链接"
        aria-label="音乐链接"
      />
      <p class="muted small field-hint">
        QQ 音乐使用设置中导入的登录态。支持单曲，不支持歌单或专辑。
      </p>
      <el-checkbox v-model="allowPreview"
        >允许导入平台提供的试听片段</el-checkbox
      >
      <template #footer
        ><el-button @click="dialog = false">取消</el-button
        ><el-button
          type="primary"
          :loading="busy"
          :disabled="!url.trim()"
          @click="importUrl"
          >开始导入</el-button
        ></template
      >
    </el-dialog>
  </div>
</template>
<style scoped>
.music-library {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  min-width: 0;
}
.music-library > .el-table {
  flex: 1;
  min-height: 0;
}
.music-tools {
  flex-wrap: wrap;
  gap: 8px;
}
.music-tools .el-button + .el-button {
  margin-left: 0;
}
.music-player {
  height: 38px;
  width: 100%;
  flex-shrink: 0;
  margin: 8px 0;
}
</style>
