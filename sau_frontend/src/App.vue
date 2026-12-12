<script setup lang="ts">
import { computed, onMounted, onUnmounted } from "vue";
import { useRoute } from "vue-router";
import {
  House,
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
import { connectLive, state, isActive } from "./state";
import { connection } from "./api";
import TaskDrawer from "./components/TaskDrawer.vue";
import VideoPreview from "./components/VideoPreview.vue";

const route = useRoute();
const groups = [
  {
    label: "概览",
    links: [{ path: "/", label: "工作台", icon: House }],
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
  </el-config-provider>
</template>
