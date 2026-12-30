<script setup lang="ts">
import { computed } from "vue";
import { labels } from "../automation";
import type {
  Candidate,
  Config,
  Review,
  Run,
  Subscription,
} from "../automation";

const props = defineProps<{
  subscriptions: Subscription[];
  candidates: Candidate[];
  runs: Run[];
  reviews: Review[];
  config?: Config;
}>();

const emit = defineEmits<{
  select: [tab: "chat" | "subs" | "candidates" | "tasks" | "reviews" | "settings"];
  create: [];
}>();

const working = computed(
  () =>
    props.runs.filter((item) =>
      ["download", "detect", "processing", "copy", "publishing"].includes(
        item.status,
      ),
    ).length,
);
const published = computed(
  () => props.runs.filter((item) => item.status === "published").length,
);
const attention = computed(
  () =>
    props.runs.filter((item) =>
      ["correct", "failed", "unknown", "publish_failed"].includes(
        item.status,
      ),
    ).length,
);
const activeStage = computed(() => {
  if (props.reviews.length) return 4;
  if (working.value) return 3;
  if (props.candidates.length) return 2;
  return 1;
});
const stage = computed(() => {
  const stages = [
    {
      title: "发现内容",
      description: "频道正在检查新视频。",
      action: "subs" as const,
      actionText: "管理频道",
    },
    {
      title: "筛选选题",
      description: "从候选视频中挑选符合主题的内容。",
      action: "candidates" as const,
      actionText: "处理选题",
    },
    {
      title: "生成成片",
      description: "视频正在下载、处理或生成平台文案。",
      action: "tasks" as const,
      actionText: "查看任务",
    },
    {
      title: "审核发布",
      description: "成片等待人工确认后发布。",
      action: "reviews" as const,
      actionText: "进入审核",
    },
  ];
  return stages[activeStage.value - 1];
});
const focusItems = computed(() => {
  if (activeStage.value === 4) return props.reviews.slice(0, 4);
  if (activeStage.value === 3) return props.runs.slice(0, 4);
  return props.candidates.slice(0, 4);
});
const focusCount = computed(() => {
  if (activeStage.value === 4) return props.reviews.length;
  if (activeStage.value === 3) return working.value;
  return props.candidates.length;
});
const status = (value: string) => labels[value] || value;
const select = (tab: "chat" | "subs" | "candidates" | "tasks" | "reviews" | "settings") =>
  emit("select", tab);
</script>

<template>
  <section class="agent-home">
    <div class="home-hero">
      <div>
        <p class="eyebrow">内容运营总览</p>
        <h2>今天的运营节奏</h2>
        <p class="home-subtitle">从频道发现内容，经过筛选和处理，最后由你确认发布。</p>
      </div>
      <div class="hero-actions">
        <button class="quiet-button" type="button" @click="select('chat')">打开 AI 助手</button>
        <button class="primary-button" type="button" @click="emit('create')">新建订阅</button>
      </div>
    </div>

    <div class="stage-progress" aria-label="运营流程">
      <template v-for="(item, index) in ['发现内容', '筛选选题', '生成成片', '审核发布']" :key="item">
        <button
          class="stage-step"
          :class="{ active: index + 1 <= activeStage, current: index + 1 === activeStage }"
          type="button"
          @click="select(['subs', 'candidates', 'tasks', 'reviews'][index] as 'subs' | 'candidates' | 'tasks' | 'reviews')"
        >
          <span>{{ index + 1 }}</span><strong>{{ item }}</strong>
        </button>
        <i v-if="index < 3" class="stage-line" :class="{ active: index + 1 < activeStage }" />
      </template>
    </div>

    <div class="home-grid">
      <section class="focus-panel">
        <div class="focus-heading">
          <div>
            <p class="section-kicker">当前阶段</p>
            <h3>{{ stage.title }}</h3>
            <p>{{ stage.description }}</p>
          </div>
          <span class="focus-count">{{ focusCount }}</span>
        </div>

        <div class="focus-list">
          <button
            v-for="item in focusItems"
            :key="item.id"
            class="focus-row"
            type="button"
            @click="select(stage.action)"
          >
            <span class="focus-mark">
              {{ "score" in item && item.score != null ? item.score : "·" }}
            </span>
            <span class="focus-copy">
              <strong>{{ item.title }}</strong>
              <small>
                {{ "reason" in item && item.reason ? item.reason : status(item.status) }}
              </small>
            </span>
            <span class="focus-arrow">›</span>
          </button>
          <div v-if="!focusItems.length" class="empty-state">
            当前没有需要处理的内容。可以先添加一个频道。
          </div>
        </div>
        <button class="primary-button" type="button" @click="select(stage.action)">
          {{ stage.actionText }}
        </button>
      </section>

      <aside class="home-side">
        <section class="side-card">
          <div class="section-kicker">流程状态</div>
          <div class="metric-row"><strong>{{ working }}</strong><span>执行中</span></div>
          <div class="metric-row"><strong>{{ props.reviews.length }}</strong><span>待审核</span></div>
          <div class="metric-row"><strong>{{ published }}</strong><span>已发布</span></div>
          <div class="metric-row"><strong>{{ attention }}</strong><span>需处理</span></div>
        </section>
        <section class="side-card">
          <div class="section-kicker">自动化状态</div>
          <h4>频道检查正常</h4>
          <p>当前有 {{ subscriptions.length }} 个订阅频道。</p>
          <button class="quiet-button" type="button" @click="select('subs')">管理频道</button>
        </section>
        <section class="side-card">
          <div class="section-kicker">下一步</div>
          <h4>{{ stage.title }}</h4>
          <p>{{ stage.description }}</p>
          <button class="quiet-button" type="button" @click="select(stage.action)">
            {{ stage.actionText }}
          </button>
        </section>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.agent-home {
  display: grid;
  gap: 18px;
}
.home-hero,
.home-grid,
.stage-progress {
  display: grid;
  gap: 18px;
}
.home-hero {
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: end;
}
.eyebrow,
.section-kicker {
  margin: 0 0 6px;
  color: var(--text-3);
  font-size: 12px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.home-hero h2,
.focus-heading h3,
.side-card h4 {
  margin: 0;
}
.home-subtitle,
.focus-heading p,
.side-card p {
  margin: 8px 0 0;
  color: var(--text-2);
  line-height: 1.6;
}
.hero-actions {
  display: flex;
  gap: 10px;
  align-items: center;
}
.primary-button,
.quiet-button,
.stage-step,
.focus-row {
  border: 0;
  font: inherit;
  cursor: pointer;
}
.primary-button {
  padding: 10px 16px;
  border-radius: 8px;
  background: var(--brand);
  color: #fff;
}
.quiet-button {
  padding: 7px 0;
  background: transparent;
  color: var(--brand);
}
.stage-progress {
  grid-template-columns: auto minmax(24px, 1fr) auto minmax(24px, 1fr) auto minmax(24px, 1fr) auto;
  align-items: center;
  gap: 12px;
  padding: 18px 22px;
  border: 1px solid var(--line-1);
  border-radius: 14px;
  background: var(--surface-1);
}
.stage-step {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0;
  background: transparent;
  color: var(--text-3);
  white-space: nowrap;
}
.stage-step span {
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  border-radius: 50%;
  background: var(--surface-2);
}
.stage-step.active {
  color: var(--brand);
}
.stage-step.active span {
  background: var(--brand);
  color: #fff;
}
.stage-step.current strong {
  font-weight: 700;
}
.stage-line {
  height: 2px;
  background: var(--line-1);
}
.stage-line.active {
  background: var(--brand);
}
.home-grid {
  grid-template-columns: minmax(0, 1.5fr) minmax(280px, 0.5fr);
}
.focus-panel,
.side-card {
  padding: 24px;
  border: 1px solid var(--line-1);
  border-radius: 14px;
  background: var(--surface-1);
}
.focus-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  margin-bottom: 20px;
}
.focus-count {
  display: grid;
  min-width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 50%;
  background: var(--brand-weak);
  color: var(--brand);
  font-size: 18px;
  font-weight: 700;
}
.focus-list {
  display: grid;
  gap: 0;
}
.focus-row {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 13px 0;
  border-bottom: 1px solid var(--line-1);
  background: transparent;
  color: var(--text-1);
  text-align: left;
}
.focus-row:hover {
  color: var(--brand);
}
.focus-mark {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 50%;
  background: var(--brand-weak);
  color: var(--brand);
  font-weight: 600;
}
.focus-copy {
  display: grid;
  min-width: 0;
  gap: 4px;
}
.focus-copy strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.focus-copy small {
  overflow: hidden;
  color: var(--text-3);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.focus-arrow {
  color: var(--text-3);
  font-size: 24px;
}
.focus-panel > .primary-button {
  margin-top: 20px;
}
.home-side {
  display: grid;
  align-content: start;
  gap: 12px;
}
.metric-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding: 13px 0;
  border-bottom: 1px solid var(--line-1);
}
.metric-row:last-child {
  border-bottom: 0;
}
.metric-row strong {
  font-size: 24px;
}
.metric-row span {
  color: var(--text-3);
  font-size: 12px;
}
.side-card h4 {
  margin-top: 10px;
}
.side-card .quiet-button {
  margin-top: 12px;
}
.empty-state {
  padding: 38px 20px;
  border: 1px dashed var(--line-1);
  border-radius: 10px;
  color: var(--text-3);
  text-align: center;
}
@media (max-width: 900px) {
  .home-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 720px) {
  .home-hero {
    grid-template-columns: 1fr;
  }
  .hero-actions {
    justify-content: flex-start;
  }
  .stage-progress {
    grid-template-columns: 1fr 1fr;
  }
  .stage-line {
    display: none;
  }
}
</style>
