<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRoute } from "vue-router";
import { ElMessage } from "element-plus";
import {
  House,
  MagicStick,
  Promotion,
  FolderOpened,
  Star,
  Film,
  Headset,
  Stamp,
  Download,
  User,
  Setting,
  Monitor,
} from "@element-plus/icons-vue";
import {
  BrowserHelperUnavailable,
  importYouTubeCookiesFromBrowser,
} from "./browser-cookie-import";
import { ApiError, connection, post } from "./api";
import {
  connectLive,
  continueYouTubeCookieRecoveryInPage,
  drawerTask,
  isActive,
  refresh,
  state,
  youtubeCookieRecoveryTask,
} from "./state";
import TaskDrawer from "./components/TaskDrawer.vue";
import VideoPreview from "./components/VideoPreview.vue";

const route = useRoute();
const groups = [
  {
    label: "概览",
    links: [
      { path: "/", label: "工作台", icon: House },
      { path: "/agent", label: "智能运营", icon: MagicStick },
    ],
  },
  {
    label: "内容",
    links: [
      { path: "/materials", label: "素材库", icon: FolderOpened },
      { path: "/favorites", label: "视频收藏", icon: Star },
      { path: "/processing", label: "视频处理", icon: Film },
      { path: "/logos", label: "Logo 水印", icon: Stamp },
      { path: "/music", label: "音乐库", icon: Headset },
    ],
  },
  {
    label: "分发",
    links: [
      { path: "/publish", label: "发布中心", icon: Promotion },
      { path: "/downloads", label: "下载中心", icon: Download },
    ],
  },
  {
    label: "配置",
    links: [
      { path: "/accounts", label: "账号管理", icon: User },
      { path: "/settings", label: "设置", icon: Setting },
    ],
  },
];
const activeCount = computed(
  () => state.tasks.filter((t) => isActive(t) && t.kind !== "preview").length,
);
let disconnect = () => {};
const recoveryBusy = ref(false);
async function recoverYouTubeDownload() {
  const task = youtubeCookieRecoveryTask.value;
  if (!task || recoveryBusy.value) return;
  recoveryBusy.value = true;
  try {
    const cookies = await importYouTubeCookiesFromBrowser();
    await post("/settings/youtube-cookie/browser", { cookies });
    const retried = await post<{ id: string }>(
      `/tasks/${encodeURIComponent(task.id)}/retry`,
    );
    youtubeCookieRecoveryTask.value = null;
    const handledInPage = await continueYouTubeCookieRecoveryInPage(
      task,
      retried.id,
    );
    if (!handledInPage) drawerTask.value = retried.id;
    await refresh();
    ElMessage.success(
      handledInPage
        ? "认证信息已刷新，当前页面正在继续下载"
        : "认证信息已刷新，已自动继续下载",
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      youtubeCookieRecoveryTask.value = null;
      await refresh();
      ElMessage.info("该任务已有后续重试，已关闭重复恢复提示");
      return;
    }
    if (error instanceof BrowserHelperUnavailable) {
      ElMessage.error(error.message);
    } else {
      ElMessage.error(
        error instanceof Error ? error.message : "认证刷新失败，请重试",
      );
    }
  } finally {
    recoveryBusy.value = false;
  }
}
onMounted(() => {
  disconnect = connectLive();
});
onUnmounted(() => disconnect());
</script>

<template>
  <el-config-provider>
    <div class="app-shell">
      <aside class="sidebar">
        <router-link to="/" class="brand"
          ><span class="brand-mark"><i></i><i></i><i></i></span
          ><span class="brand-name">拾光分发<small>SHIGUANG</small></span
          ><span class="version">2.1</span></router-link
        >
        <div v-for="group in groups" :key="group.label" class="nav-group">
          <div class="nav-label">{{ group.label }}</div>
          <nav :aria-label="group.label">
            <router-link
              v-for="link in group.links"
              :key="link.path"
              :to="link.path"
              class="nav-item"
              :title="link.label"
              :aria-label="link.label"
              :aria-current="route.path === link.path ? 'page' : undefined"
              :class="{ selected: route.path === link.path }"
              ><el-icon><component :is="link.icon" /></el-icon
              ><span>{{ link.label }}</span
              ><span
                v-if="link.path === '/downloads' && activeCount"
                class="nav-count"
                >{{ activeCount }}</span
              ></router-link
            >
          </nav>
        </div>
        <div class="sidebar-bottom">
          <span class="connection">
            <i :class="{ offline: !connection.online }"></i
            >{{ connection.online ? "本机服务已连接" : "连接已断开" }}
          </span>
          <span class="sidebar-workspace"
            ><el-icon><Monitor /></el-icon>本地模式 · 数据仅存此机</span
          >
        </div>
      </aside>
      <div class="main-shell">
        <el-alert
          v-if="!connection.online"
          :title="connection.error"
          type="error"
          :closable="false"
          show-icon
          class="offline-banner"
        />
        <main class="page-content">
          <div
            class="page-view"
            :class="'view-' + (route.path.slice(1) || 'dashboard')"
          >
            <router-view />
          </div>
        </main>
      </div>
    </div>
    <TaskDrawer />
    <VideoPreview />
    <el-dialog
      :model-value="!!youtubeCookieRecoveryTask"
      title="YouTube 需要重新验证"
      width="min(460px, 92vw)"
      :close-on-click-modal="false"
      @close="youtubeCookieRecoveryTask = null"
    >
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="检测到人机验证"
        description="请从当前浏览器重新加载 YouTube 登录信息。导入成功后会自动继续当前下载。"
      />
      <p class="youtube-recovery-copy">
        浏览器助手只会读取当前浏览器资料中的 YouTube 登录凭据，不会读取其他网站信息。
      </p>
      <template #footer>
        <el-button @click="youtubeCookieRecoveryTask = null">稍后处理</el-button>
        <el-button
          type="primary"
          :loading="recoveryBusy"
          @click="recoverYouTubeDownload"
        >
          重新导入并继续下载
        </el-button>
      </template>
    </el-dialog>
  </el-config-provider>
</template>

<style scoped>
.youtube-recovery-copy {
  margin: 14px 0 0;
  color: var(--text-2);
  font-size: var(--fs-1);
  line-height: 1.6;
}
</style>
