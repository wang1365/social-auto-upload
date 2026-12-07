<script setup lang="ts">
import douyin from "../assets/platforms/douyin.svg";
import kuaishou from "../assets/platforms/kuaishou.svg";
import xiaohongshu from "../assets/platforms/xiaohongshu.svg";
import { platformNames } from "../state";
defineProps<{ platform: number }>();
const logos: Record<number, string> = {
  1: xiaohongshu,
  3: douyin,
  4: kuaishou,
};
</script>
<template>
  <span
    class="platform-logo"
    :class="'logo-' + platform"
    :title="platformNames[platform]"
  >
    <img
      v-if="logos[platform]"
      :src="logos[platform]"
      :alt="platformNames[platform] + ' Logo'"
    />
    <svg
      v-else-if="platform === 2"
      viewBox="0 0 32 32"
      role="img"
      aria-label="视频号 Logo"
    >
      <path
        fill="currentColor"
        d="M4 9c0-3 3-5 5-3l8 6c3 2 3 5 0 7l-8 6c-2 2-5 0-5-3V9Z"
      />
      <path
        fill="currentColor"
        opacity=".75"
        d="M16 8c0-3 3-5 5-3l7 6c3 2 3 5 0 7l-7 6c-2 2-5 0-5-3V8Z"
      />
    </svg>
  </span>
</template>
<style scoped>
.platform-logo {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  flex: none;
  border-radius: 5px;
  background: #f4f6fa;
}
.platform-logo img,
.platform-logo svg {
  width: 18px;
  height: 18px;
}
.logo-1 {
  background: #ff2442;
}
.logo-3 {
  background: #101216;
}
.logo-4 {
  background: #ff6600;
}
.logo-1 img,
.logo-3 img,
.logo-4 img {
  filter: brightness(0) invert(1);
}
.logo-2 {
  color: #ee9a21;
  background: #fff5e7;
}
</style>
