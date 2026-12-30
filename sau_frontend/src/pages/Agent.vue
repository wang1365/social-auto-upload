<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick } from "vue";
import { useRoute } from "vue-router";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { MagicStick, Plus, Refresh } from "@element-plus/icons-vue";
import { api, post } from "../api";
import { act, confirm, date, drawerTask, state, titleOf } from "../state";
import {
  defaultRule,
  labels,
  mergeReviews,
  scanActive,
  scanTitle,
  scanSummary,
  type Session,
  type Subscription,
  type Candidate,
  type Run,
  type Review,
  type Rule,
  type Config,
} from "../automation";
import WatermarkCanvas from "../components/WatermarkCanvas.vue";
import AgentSettings from "../components/AgentSettings.vue";
import AgentRecipe from "../components/AgentRecipe.vue";
import AgentReviews from "../components/AgentReviews.vue";
import AgentHome from "../components/AgentHome.vue";
import ScanHistory from "../components/ScanHistory.vue";
const tabs = {
  overview: "运营总览",
  chat: "AI 助手",
  subs: "频道订阅",
  candidates: "选题中心",
  tasks: "自动化任务",
  reviews: "成片审核",
  settings: "助手设置",
};
const route = useRoute();
type AgentTab = keyof typeof tabs;
const requestedTab = String(route.query.tab || "");
const tab = ref<AgentTab>(
  requestedTab in tabs ? (requestedTab as AgentTab) : "overview",
);
const config = ref<Config>();
const activeModel = ref("");
function updateStatus(saved: Config) {
  const provider = saved.providers.find((p) => p.id === saved.provider);
  activeModel.value = saved.ready ? provider?.name + " · " + saved.model : "";
  if (config.value) {
    config.value.ready = saved.ready;
    config.value.used = saved.used;
  }
}
const subs = ref<Subscription[]>([]),
  candidates = ref<Candidate[]>([]),
  runs = ref<Run[]>([]),
  reviews = ref<Review[]>([]),
  sessions = ref<Session[]>([]);
const session = ref(""),
  prompt = ref(""),
  busy = ref(false),
  chatBox = ref<HTMLElement>();
const historyId = ref<number>();
const historySub = computed(() =>
  subs.value.find((s) => s.id === historyId.value),
);
const starting = ref(new Set<number>());
const requested = new Map<number, string>();
function notifyScans(items: Subscription[]) {
  for (const s of items) {
    const scan = s.last_scan;
    if (!scan || requested.get(s.id) !== scan.id || scanActive(scan)) continue;
    requested.delete(s.id);
    ElMessage({
      type: scan.status === "succeeded" ? "success" : "warning",
      message: s.config.url.split("/").pop() + " · " + scanSummary(scan),
      duration: 6000,
      showClose: true,
    });
  }
}
const ids = ref(
  String(route.query.ids || "")
    .split(",")
    .map(Number)
    .filter((n) => n > 0),
);
const thread = computed(() =>
  sessions.value.find((s) => s.id === session.value),
);
const dialog = ref(false),
  editing = ref<number>(),
  rule = ref(defaultRule()),
  ruleForm = ref<FormInstance>(),
  correct = ref<Run>(),
  drawing = ref(false);
const ruleRules: FormRules = {
  url: [
    { required: true, message: "请输入 YouTube 频道链接", trigger: "blur" },
  ],
  topic: [
    { required: true, message: "请填写 AI 选题方向", trigger: "blur" },
  ],
};
const working = computed(() =>
  runs.value.filter(
    (r) =>
      ["download", "detect", "processing", "copy", "publishing"].includes(
        r.status,
      ) && !r.paused,
  ),
);
const attention = computed(() =>
  runs.value.filter((r) =>
    ["correct", "failed", "unknown", "publish_failed"].includes(r.status),
  ),
);
let timer: number;
let sequence = 0;
async function load() {
  const n = ++sequence;
  const [s, c, w, r, h] = await Promise.all([
    api<Subscription[]>("/subscriptions"),
    api<Candidate[]>("/agent/candidates"),
    api<Run[]>("/workflows"),
    api<Review[]>("/reviews"),
    api<Session[]>("/agent/sessions"),
  ]);
  if (n !== sequence) return;
  const pending = thread.value?.pending;
  subs.value = s;
  notifyScans(s);
  candidates.value = c;
  runs.value = w;
  reviews.value = mergeReviews(reviews.value, r);
  sessions.value = h;
  if (config.value) {
    const saved = await api<Config>("/agent/settings");
    if (n === sequence) updateStatus(saved);
  }
  if (pending && !thread.value?.pending) scroll();
}
function reload() {
  void act(load);
}
function scroll() {
  nextTick(() => {
    if (chatBox.value) chatBox.value.scrollTop = chatBox.value.scrollHeight;
  });
}
async function fetchSettings() {
  config.value = { ...(await api<Config>("/agent/settings")), api_key: "" };
  updateStatus(config.value);
}
onMounted(() => {
  act(fetchSettings);
  reload();
  window.addEventListener("sau-automation", reload);
  timer = window.setInterval(() => load().catch(() => {}), 12000);
});
onUnmounted(() => {
  clearInterval(timer);
  window.removeEventListener("sau-automation", reload);
});
async function action(path: string, body?: unknown) {
  return act(async () => {
    const response = await post<{ id: string } | null>(path, body);
    await load();
    return response;
  });
}
async function send() {
  if (!prompt.value.trim() || busy.value || thread.value?.pending) return;
  busy.value = true;
  try {
    await act(async () => {
      const result = await post<{ session_id: string }>("/agent/chat", {
        message: prompt.value,
        session_id: session.value,
        material_ids: ids.value,
      });
      session.value = result.session_id;
      prompt.value = "";
      ids.value = [];
      await load();
      scroll();
    });
  } finally {
    busy.value = false;
  }
}
function openRule(value?: Rule, key?: number) {
  editing.value = key;
  rule.value = value ? JSON.parse(JSON.stringify(value)) : defaultRule();
  dialog.value = true;
}
async function saveRule() {
  if (busy.value) return;
  if (!(await ruleForm.value?.validate())) return;
  busy.value = true;
  try {
    await act(async () => {
      await api("/subscriptions" + (editing.value ? "/" + editing.value : ""), {
        method: editing.value ? "PUT" : "POST",
        body: JSON.stringify(rule.value),
      });
      dialog.value = false;
      tab.value = "subs";
      await load();
    });
  } finally {
    busy.value = false;
  }
}
function edit(r: Run) {
  correct.value = JSON.parse(JSON.stringify(r));
  drawing.value = false;
}
async function applyCorrection() {
  const r = correct.value;
  if (!r) return;
  await act(async () => {
    await post("/workflows/" + r.id + "/correct", {
      version: r.version,
      recipe: r.recipe,
      regions: r.regions,
    });
    correct.value = undefined;
    tab.value = "tasks";
    await load();
  });
}
async function saveConfig(test = false) {
  if (!config.value) return;
  const { installed, used, has_key, providers, ready, usage, ...data } = config.value;
  if (!data.model.trim() || !data.base_url.trim())
    return ElMessage.warning("请填写 API 地址和模型名称或接入点 ID");
  if (/^qwen-mt/i.test(data.model.trim()))
    return ElMessage.warning(
      "翻译专用模型无法用于智能运营，请选择通用对话模型",
    );
  await act(async () => {
    await api("/agent/settings", { method: "PUT", body: JSON.stringify(data) });
    await fetchSettings();
    if (test) {
      const result = await post<{ id: string }>("/agent/test");
      drawerTask.value = result.id;
    } else ElMessage.success("已保存助手设置");
  });
}
async function cancel(id: number) {
  if (await confirm("停止后续步骤并取消当前任务？已完成的素材会保留。"))
    await action("/workflows/" + id + "/cancel");
}
async function republish(r: Run) {
  if (
    !(await confirm(
      "将使用原成片和文案向已开启真实发布权限的账号提交正式发布，确认继续？",
      "确认正式发布",
    ))
  )
    return;
  const result = await action("/workflows/" + r.id + "/republish");
  if (result) ElMessage.success("已提交正式发布任务");
}
async function checkChannel(id: number, backfill = false) {
  if (starting.value.has(id)) return;
  if (
    backfill &&
    !(await confirm(
      "补采每个视频分区最近 100 条内容？会按规则筛选并消耗模型额度。",
    ))
  )
    return;
  starting.value.add(id);
  try {
    await act(async () => {
      const task = await post<{ id: string }>(
        "/subscriptions/" + id + "/scan" + (backfill ? "?history=true" : ""),
      );
      requested.set(id, task.id);
      ElMessage.info(backfill ? "已提交历史补采" : "已提交频道检查");
      await load();
    });
  } finally {
    starting.value.delete(id);
  }
}
</script>
<template>
  <div class="operations">
    <div class="page-heading">
      <div>
        <div class="eyebrow">内容运营</div>
        <h1>智能运营</h1>
      </div>
      <div class="actions">
        <el-tag v-if="activeModel" class="active-model" :title="activeModel">{{
          activeModel
        }}</el-tag>
        <el-button
          :icon="Refresh"
          circle
          aria-label="刷新"
          @click="reload"
        /><el-button type="primary" :icon="Plus" @click="openRule()"
          >新建订阅</el-button
        >
      </div>
    </div>
    <div class="page-tabs">
      <button
        v-for="(name, key) in tabs"
        :key="key"
        :class="{ active: tab === key }"
        @click="tab = key"
      >
        {{ name
        }}<b v-if="key === 'reviews' && reviews.length">
          {{ reviews.length }}</b
        >
      </button>
    </div>
    <div v-if="tab !== 'settings' && config && !config.ready" class="notice">
      请先配置助手模型，才能对话、筛选及生成文案。<el-button
        link
        type="primary"
        @click="tab = 'settings'"
        >前往设置</el-button
      >
    </div>
    <AgentHome
      v-if="tab === 'overview'"
    :subscriptions="subs"
    :candidates="candidates"
    :runs="runs"
    :reviews="reviews"
    :config="config"
    @select="tab = $event"
    @create="openRule()"
  />
    <template v-if="tab === 'chat'">
      <div class="desk panel">
        <aside>
          <el-button
            style="width: 100%"
            :icon="Plus"
            @click="
              session = '';
              prompt = '';
            "
            >新对话</el-button
          >
          <h3>历史对话</h3>
          <button
            class="line-btn"
            v-for="s in sessions"
            :key="s.id"
            :class="{ current: session === s.id }"
            @click="
              session = s.id;
              scroll();
            "
          >
            {{ s.messages[0]?.message || s.pending || "新会话" }}
          </button>
        </aside>
        <section class="conversation">
          <div class="history" ref="chatBox">
            <div v-if="!thread" class="intro">
              <el-icon :size="26"><MagicStick /></el-icon>
              <h2>今天要处理哪些视频？</h2>
              <p class="muted">
                给我视频链接，或从素材库选择视频。成片由你审核后发布。
              </p>
              <button
                v-for="sample in [
                  '订阅这个 YouTube 频道，每天挑选 3 条 AI 科技视频：',
                  '识别所选素材的固定水印，生成各平台文案',
                  '检查所有已启用的订阅，告诉我有哪些任务需要处理',
                ]"
                :key="sample"
                class="sample"
                @click="prompt = sample"
              >
                {{ sample }}
              </button>
            </div>
            <div
              v-for="(m, i) in thread?.messages"
              :key="i"
              class="bubble"
              :class="m.role"
            >
              <small>{{ m.role === "user" ? "我" : "拾光助手" }}</small>
              <div>{{ m.message }}</div>
              <el-button
                v-if="m.subscription"
                type="primary"
                plain
                @click="openRule(m.subscription)"
                >检查并启用订阅</el-button
              >
              <el-button
                v-if="m.runs?.length"
                link
                type="primary"
                @click="tab = 'tasks'"
                >查看任务 #{{ m.runs.join("、#") }}</el-button
              >
            </div>
            <div v-if="thread?.pending" class="bubble user">
              {{ thread.pending }}
            </div>
            <p v-if="thread?.pending" class="muted">正在理解指令…</p>
          </div>
          <div class="compose">
            <el-select
              v-model="ids"
              multiple
              filterable
              collapse-tags
              :multiple-limit="30"
              placeholder="附加素材（可选）"
            >
              <el-option
                v-for="m in state.materials"
                :key="m.id"
                :label="titleOf(m)"
                :value="m.id"
            /></el-select>
            <el-input
              v-model="prompt"
              type="textarea"
              resize="none"
              maxlength="4000"
              :rows="3"
              placeholder="输入运营需求，Ctrl + Enter 发送"
              @keydown.ctrl.enter.prevent="send"
            />
            <div class="row">
              <small>仅处理你有权使用的素材</small
              ><el-button
                type="primary"
                :loading="busy || !!thread?.pending"
                :disabled="!prompt.trim()"
                @click="send"
                >发送</el-button
              >
            </div>
          </div>
        </section>
        <aside class="summary">
          <h2>运营进度</h2>
          <button
            v-for="stat in [
              { n: working.length, t: '执行中', page: 'tasks' },
              { n: attention.length, t: '需处理', page: 'tasks' },
              { n: reviews.length, t: '待审核', page: 'reviews' },
            ]"
            :key="stat.t"
            class="stat"
            @click="tab = stat.page"
          >
            {{ stat.t }}<strong>{{ stat.n }}</strong>
          </button>
          <h3>最近任务</h3>
          <p v-if="!runs.length" class="muted">还没有任务</p>
          <button
            class="line-btn"
            v-for="r in runs.slice(0, 6)"
            :key="r.id"
            @click="tab = 'tasks'"
          >
            {{ r.title
            }}<small>{{ r.paused ? "已暂停" : labels[r.status] }}</small>
          </button>
        </aside>
      </div>
    </template>
    <template v-if="tab === 'subs'">
      <p class="hint">
        首次检查只记录当前位置。服务运行期间自动查新，关闭浏览器不影响任务。暂停后保留已创建的任务。
      </p>
      <el-empty
        v-if="!subs.length"
        description="添加 YouTube 频道，自动发现新视频"
        ><el-button @click="openRule()">添加频道</el-button></el-empty
      >
      <section class="panel card" v-for="s in subs" :key="s.id">
        <div class="row">
          <strong>{{ s.config.url }}</strong><el-tag>{{
            s.task ? "检查中" : s.enabled ? "已启用" : "已暂停"
          }}</el-tag>
        </div>
        <p>{{ s.config.topic }}</p>
        <p class="muted">
          每 {{ s.config.interval }} 分钟 · 每天最多
          {{ s.config.daily_limit }} 条 · {{ s.config.threshold }} 分起
        </p>
        <div v-if="s.last_scan" class="scan-result" role="status">
          <span class="muted"
            >{{ scanTitle(s.last_scan) }} ·
            {{ date(s.last_scan.updated_at, true) }}</span
          >
          <p
            :class="{
              error:
                !scanActive(s.last_scan) && s.last_scan.status !== 'succeeded',
            }"
          >
            {{ scanSummary(s.last_scan) }}
          </p>
          <el-button
            v-if="s.last_scan.added"
            type="primary"
            link
            @click="tab = 'candidates'"
            >前往选题中心</el-button
          >
        </div>
        <p v-else-if="s.error" class="error">{{ s.error }}</p>
        <p v-else class="muted">
          {{ s.checked ? "上次成功检查 " + date(s.checked, true) : "尚未检查" }}
        </p>
        <div class="actions">
          <el-button :disabled="!!s.task" @click="openRule(s.config, s.id)"
            >编辑</el-button
          ><el-button
            :loading="!!s.task || starting.has(s.id)"
            @click="checkChannel(s.id)"
            >{{
              s.task || starting.has(s.id) ? "检查中" : "立即检查"
            }}</el-button
          ><el-button
            :disabled="!!s.task || starting.has(s.id)"
            @click="checkChannel(s.id, true)"
            >补采历史</el-button
          ><el-button @click="historyId = s.id">检查记录</el-button
          ><el-button
            @click="
              action('/subscriptions/' + s.id + '/enabled?value=' + !s.enabled)
            "
            >{{ s.enabled ? "暂停" : "启用" }}</el-button
          >
        </div>
      </section>
      <ScanHistory
        v-if="historySub"
        :sub="historySub"
        @close="historyId = undefined"
      />
    </template>
    <template v-if="tab === 'candidates'">
      <p v-if="config && config.used >= config.daily_calls" class="notice">
        今日模型轮次已用完。新候选将等待额度恢复，已失败的任务可手动重试。
      </p>
      <p class="hint">
        AI 根据标题和简介评估。达到订阅分数自动入队，60
        分以上未达标的内容留给你挑选。
      </p>
      <el-empty
        v-if="!candidates.length"
        description="发现新视频后，选题结果会显示在这里"
      />
      <section class="panel card" v-for="v in candidates" :key="v.id">
        <div class="row">
          <a :href="v.url" target="_blank" rel="noreferrer">{{
            v.title
          }}</a><el-tag
            >{{ v.score != null ? v.score + " 分 · " : ""
            }}{{ labels[v.status] }}</el-tag
          >
        </div>
        <p v-if="v.reason">{{ v.reason }}</p>
        <div class="actions" v-if="!['scoring', 'started'].includes(v.status)">
          <el-button
            v-if="v.status === 'failed'"
            @click="action('/agent/candidates/' + v.id + '/retry')"
            >重试</el-button
          >
          <el-button
            v-if="['hold', 'skipped'].includes(v.status)"
            @click="action('/agent/candidates/' + v.id + '/select')"
            >加入下载</el-button
          >
          <el-button
            v-if="v.status !== 'skipped'"
            @click="action('/agent/candidates/' + v.id + '/skip')"
            >跳过</el-button
          >
        </div>
      </section>
    </template>
    <template v-if="tab === 'tasks'">
      <p class="hint">
        {{ working.length }} 条执行中 · {{ attention.length }} 条需处理 ·
        {{ runs.filter((r) => r.status === "published").length }} 条已发布
      </p>
      <el-empty v-if="!runs.length" description="还没有自动化任务" />
      <section class="panel card" v-for="r in runs" :key="r.id">
        <div class="row">
          <strong>#{{ r.id }} · {{ r.title }}</strong
          ><el-tag>{{ r.paused ? "已暂停" : labels[r.status] }}</el-tag>
        </div>
        <p v-if="r.error" class="error">{{ r.error }}</p>
        <el-progress
          v-if="r.progress != null"
          :percentage="Math.min(100, Math.max(r.progress, 0))"
        />
        <div class="actions">
          <el-button
            v-if="r.task"
            link
            type="primary"
            @click="drawerTask = r.task"
            >{{ r.phase || "查看任务" }}</el-button
          >
          <el-button
            v-if="
              r.status === 'correct' || (r.status === 'failed' && r.original)
            "
            type="primary"
            @click="edit(r)"
            >校正处理参数</el-button
          >
          <el-button v-if="r.status === 'review'" @click="tab = 'reviews'"
            >查看成片</el-button
          >
          <el-button
            v-if="r.status === 'simulated'"
            type="primary"
            @click="republish(r)"
            >正式发布</el-button
          >
          <el-button
            v-if="r.paused || r.status === 'failed'"
            @click="action('/workflows/' + r.id + '/resume')"
            >恢复</el-button
          >
          <el-button
            v-else-if="r.task"
            @click="action('/workflows/' + r.id + '/pause')"
            >当前步骤后暂停</el-button
          >
          <el-button
            v-if="r.task || ['correct', 'failed'].includes(r.status)"
            @click="cancel(r.id)"
            >取消</el-button
          >
          <el-button
            v-for="t in r.receipts"
            :key="t.id"
            link
            type="primary"
            @click="drawerTask = t.id"
            >{{
              state.accounts.find((a) => a.id === t.account_id)?.userName ||
              "账号"
            }}
            · {{ t.phase }}</el-button
          >
        </div>
      </section>
    </template>
    <AgentReviews
      v-if="tab === 'reviews'"
      :items="reviews"
      @edit="edit"
      @reload="reload"
    />

    <AgentSettings
      v-if="tab === 'settings' && config"
      v-model="config"
      :accounts="state.accounts"
      @save="saveConfig"
    />
    <el-dialog
      v-model="dialog"
      :title="editing ? '修改订阅' : '确认 YouTube 频道订阅'"
      width="min(720px,94vw)"
      destroy-on-close
    >
      <p class="muted small">带 * 的项目为必填项。</p>
      <el-form
        ref="ruleForm"
        :model="rule"
        :rules="ruleRules"
        label-position="top"
      >
        <el-form-item label="频道链接" prop="url" required
          ><el-input
            v-model="rule.url"
            :disabled="!!editing"
            placeholder="https://www.youtube.com/@频道名称"
        /></el-form-item>
        <el-form-item label="AI 选题方向" prop="topic" required
          ><el-input
            type="textarea"
            v-model="rule.topic"
            placeholder="描述想要和不想要的内容"
        /></el-form-item>
        <div class="fields">
          <el-form-item label="视频类型"
            ><el-select v-model="rule.feed"
              ><el-option value="both" label="全部" /><el-option
                value="videos"
                label="普通视频" /><el-option
                value="shorts"
                label="Shorts" /></el-select
          ></el-form-item>
          <el-form-item label="检查间隔（分钟）"
            ><el-input-number v-model="rule.interval" :min="5"
          /></el-form-item>
          <el-form-item label="每日上限"
            ><el-input-number v-model="rule.daily_limit" :min="1" :max="100"
          /></el-form-item>
          <el-form-item label="最低评分"
            ><el-input-number v-model="rule.threshold" :min="60" :max="100"
          /></el-form-item>
          <el-form-item label="最短时长（秒）"
            ><el-input-number v-model="rule.min_seconds" :min="0"
          /></el-form-item>
          <el-form-item label="最长时长（秒）"
            ><el-input-number v-model="rule.max_seconds" :min="1"
          /></el-form-item>
        </div>
        <el-input v-model="rule.exclude" placeholder="标题排除词，用逗号分隔" />
        <AgentRecipe v-model="rule.recipe" />
        <p class="muted">
          仅订阅你有权加工与发布的内容。自动处理后须在成片审核中确认发布。
        </p>
      </el-form>
      <template #footer
        ><el-button @click="dialog = false">取消</el-button
        ><el-button type="primary" :loading="busy" @click="saveRule">{{
          editing ? "保存规则" : "确认启用"
        }}</el-button></template
      >
    </el-dialog>
    <el-dialog
      :model-value="!!correct"
      title="校正固定水印与处理参数"
      width="min(760px,94vw)"
      @close="correct = undefined"
      destroy-on-close
    >
      <template v-if="correct">
        <p>
          检查黄色区域。打开框选后，在原片上拖动添加区域。没有水印时可清空区域继续。
        </p>
        <WatermarkCanvas
          :material-id="correct.original"
          :regions="correct.regions"
          :drawing="drawing"
          @add="
            (region) =>
              correct &&
              correct.regions.length < 8 &&
              correct.regions.push(region)
          "
        />
        <div class="actions">
          <el-switch v-model="drawing" active-text="框选" /><el-button
            @click="correct.regions = []"
            >清空区域</el-button
          >
          <el-tag
            v-for="(_, i) in correct.regions"
            :key="i"
            closable
            @close="correct.regions.splice(i, 1)"
            >区域 {{ i + 1 }}</el-tag
          >
        </div>
        <AgentRecipe v-model="correct.recipe" correcting />
      </template>
      <template #footer
        ><el-button @click="correct = undefined">取消</el-button
        ><el-button type="primary" @click="applyCorrection"
          >按当前区域重新生成</el-button
        ></template
      >
    </el-dialog>
  </div>
</template>
<style scoped>
.operations {
  color: var(--text-1);
}
.active-model {
  max-width: 340px;
  overflow: hidden;
}
.operations h2,
.operations h3,
.operations p {
  margin: 0;
  line-height: 1.65;
}
.operations h3 {
  font-size: 13px;
  margin: 22px 0 8px;
  color: var(--text-3);
}
.notice,
.hint {
  padding: 12px 16px;
  background: var(--brand-weak);
  color: var(--text-2);
  border-radius: 8px;
  margin-bottom: 14px !important;
}
.row,
.actions,
.stat {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.row,
.stat {
  justify-content: space-between;
}
.actions .el-button {
  margin-left: 0;
}
.desk {
  padding: 0 !important;
  display: grid;
  grid-template-columns: minmax(160px, 1fr) minmax(360px, 3fr) minmax(
      180px,
      1fr
    );
  height: clamp(510px, 66vh, 850px);
  overflow: hidden;
}
.desk aside {
  background: var(--surface-2);
  padding: 16px;
  overflow: auto;
}
.conversation {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-inline: 1px solid var(--line-1);
}
.history {
  padding: 20px;
  overflow: auto;
  flex: 1;
}
.compose {
  padding: 14px;
  display: grid;
  gap: 10px;
  border-top: 1px solid var(--line-1);
}
.line-btn,
.stat,
.sample {
  font: inherit;
  text-align: left;
  border: 0;
  background: transparent;
  cursor: pointer;
  padding: 10px;
  width: 100%;
  border-radius: 8px;
  color: var(--text-2);
}
.line-btn {
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}
.line-btn:hover,
.line-btn.current,
.sample:hover,
.stat:hover {
  background: var(--brand-weak);
  color: var(--brand);
}
.stat {
  margin-top: 9px;
  background: var(--surface-1);
  border: 1px solid var(--line-1);
}
.stat strong {
  color: var(--brand);
  font-size: 20px;
}
.intro {
  max-width: 490px;
  margin: 4% auto;
  display: grid;
  gap: 10px;
}
.intro .el-icon {
  color: var(--brand);
}
.sample {
  border: 1px solid var(--line-1);
  font-size: 13px;
}
.bubble {
  margin: 0 0 12px;
  padding: 12px 16px;
  border-radius: 12px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--surface-2);
  line-height: 1.7;
}
.bubble.user {
  background: var(--brand-weak);
  margin-left: 12%;
}
small {
  display: block;
  color: var(--text-3);
}
.card {
  margin-bottom: 12px;
  padding: 18px;
  display: grid;
  gap: 10px;
  overflow-wrap: anywhere;
}
.card a {
  color: var(--brand);
}
.scan-result {
  background: var(--surface-2);
  padding: 10px 14px;
  border-radius: 8px;
}
.scan-result .muted {
  font-size: 12px;
}
.fields {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0 12px;
}
.fields .el-input-number {
  width: 100%;
}
.error {
  color: var(--danger);
}
@media (max-width: 1100px) {
  .desk {
    grid-template-columns: 165px minmax(0, 1fr);
  }
  .summary {
    display: none;
  }
}
@media (max-width: 720px) {
  .desk {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto 1fr;
    height: 75vh;
  }
  .desk aside:first-child {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px;
    overflow: auto;
  }
  .desk aside:first-child h3 {
    display: none;
  }
  .line-btn {
    flex: 0 0 135px;
  }
  .fields {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .history {
    padding: 12px;
  }
  .page-tabs {
    overflow: auto;
    white-space: nowrap;
  }
}
</style>
