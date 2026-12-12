<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, post } from "../api";
import { act } from "../state";
import {
  defaultLogoStyle,
  logoImage,
  renderLogo,
  type Logo,
  type LogoStyle,
} from "../logo";

const logos = ref<Logo[]>([]),
  selected = ref(""),
  preview = ref(""),
  saving = ref(false);
const name = ref("阿拉斯加牛 · 冰川山峰");
const style = reactive<LogoStyle>({ ...defaultLogoStyle });
const surface = ref("dark");
let revision = 0;
const templates = [
  { value: "alpine", label: "冰川山峰", hint: "雪峰 × 牛角，个人品牌标识" },
  { value: "badge", label: "圆章署名", hint: "圆形图章，简洁醒目" },
  { value: "minimal", label: "纯文字", hint: "轻量署名，适合角落水印" },
] as const;
async function refresh() {
  logos.value = await api<Logo[]>("/logos");
}
function create() {
  selected.value = "";
  name.value = "阿拉斯加牛 · 新水印";
  Object.assign(style, defaultLogoStyle);
}
function edit(logo: Logo) {
  selected.value = logo.id;
  name.value = logo.name;
  Object.assign(style, logo.style);
}
async function redraw() {
  const current = ++revision;
  const png = await renderLogo({ ...style });
  if (current === revision) preview.value = png;
}
watch(
  () => JSON.stringify(style),
  () => void redraw(),
  { immediate: true },
);
onMounted(() =>
  act(async () => {
    await refresh();
    if (logos.value[0]) edit(logos.value[0]);
  }),
);
async function save(copy = false) {
  if (!name.value.trim() || !style.text.trim()) {
    ElMessage.warning("请填写 Logo 名称和账号名");
    return;
  }
  saving.value = true;
  try {
    await act(async () => {
      const payload = {
        name: name.value,
        style: { ...style },
        image: await renderLogo({ ...style }),
      };
      const row =
        selected.value && !copy
          ? await api<Logo>(`/logos/${selected.value}`, {
              method: "PUT",
              body: JSON.stringify(payload),
            })
          : await post<Logo>("/logos", payload);
      await refresh();
      edit(row);
      ElMessage.success("Logo 已保存，可在视频预处理中添加");
    });
  } finally {
    saving.value = false;
  }
}
async function remove(logo: Logo) {
  try {
    await ElMessageBox.confirm(
      `删除“${logo.name}”？已提交的任务仍保留原 Logo。`,
      "删除 Logo",
      { type: "warning" },
    );
  } catch {
    return;
  }
  await act(async () => {
    await api(`/logos/${logo.id}`, { method: "DELETE" });
    await refresh();
    if (selected.value === logo.id) create();
  });
}
function download() {
  const anchor = document.createElement("a");
  anchor.href = preview.value;
  anchor.download = (name.value || "Logo") + ".png";
  anchor.click();
}
</script>

<template>
  <div class="page-heading">
    <div>
      <h1>Logo 水印</h1>
      <p>制作个人品牌 Logo，在视频预处理中拖拽放置。</p>
    </div>
    <el-button type="primary" @click="create">新建 Logo</el-button>
  </div>
  <div class="logo-workspace">
    <section class="panel logo-library" aria-label="我的 Logo">
      <div class="panel-heading">
        <h2>我的 Logo</h2>
        <span class="muted small">{{ logos.length }} 个</span>
      </div>
      <p v-if="!logos.length" class="muted small">
        还没有 Logo，右侧制作并保存即可使用。
      </p>
      <article
        v-for="row in logos"
        :key="row.id"
        class="logo-card"
        :class="{ selected: selected === row.id }"
      >
        <button
          class="logo-card-preview checker dark"
          :aria-label="`编辑 ${row.name}`"
          @click="edit(row)"
        >
          <img :src="logoImage(row.asset_id)" :alt="row.name" />
        </button>
        <div class="logo-card-footer">
          <button class="logo-name" @click="edit(row)">{{ row.name }}</button
          ><el-button
            text
            type="danger"
            :aria-label="`删除 ${row.name}`"
            @click="remove(row)"
            >删除</el-button
          >
        </div>
      </article>
    </section>
    <section class="panel logo-designer" aria-label="Logo 制作">
      <div class="panel-heading">
        <h2>{{ selected ? "编辑 Logo" : "制作 Logo" }}</h2>
        <span class="muted small">透明 PNG · 1000 × 260</span>
      </div>
      <div class="logo-live checker" :class="surface">
        <img v-if="preview" :src="preview" alt="Logo 实时预览" />
      </div>
      <div class="logo-surface">
        <span class="muted small">预览背景</span
        ><el-radio-group v-model="surface" size="small"
          ><el-radio-button value="dark">深色</el-radio-button
          ><el-radio-button value="light">浅色</el-radio-button></el-radio-group
        >
      </div>
      <div class="template-grid">
        <button
          v-for="item in templates"
          :key="item.value"
          :class="{ active: style.template === item.value }"
          @click="style.template = item.value"
        >
          <strong>{{ item.label }}</strong
          ><small>{{ item.hint }}</small>
        </button>
      </div>
      <el-form label-position="top" class="logo-form" @submit.prevent>
        <el-form-item label="Logo 名称"
          ><el-input v-model="name" maxlength="80" aria-label="Logo 名称"
        /></el-form-item>
        <el-form-item label="个人账号名"
          ><el-input
            v-model="style.text"
            maxlength="24"
            show-word-limit
            aria-label="个人账号名"
        /></el-form-item>
        <div class="logo-colors">
          <label
            >文字颜色<el-color-picker
              v-model="style.foreground"
              aria-label="文字颜色" /></label
          ><label
            >点缀颜色<el-color-picker
              v-model="style.accent"
              aria-label="点缀颜色" /></label
          ><label
            >背景颜色<el-color-picker
              v-model="style.background"
              aria-label="背景颜色" /></label
          ><el-checkbox v-model="style.backgroundEnabled">显示底板</el-checkbox>
        </div>
      </el-form>
      <p class="muted small">
        关闭底板可导出透明
        Logo；进入发布中心的预处理后，可调整位置、大小和透明度。
      </p>
      <div class="logo-actions">
        <el-button type="primary" :loading="saving" @click="save()"
          >保存 Logo</el-button
        ><el-button v-if="selected" :disabled="saving" @click="save(true)"
          >另存为新 Logo</el-button
        ><el-button :disabled="!preview" @click="download">导出 PNG</el-button
        ><router-link to="/processing">去处理视频 →</router-link>
      </div>
    </section>
  </div>
</template>

<style scoped>
.logo-workspace {
  display: grid;
  grid-template-columns: minmax(240px, 300px) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.logo-library,
.logo-designer {
  padding: 18px;
}
.panel-heading,
.logo-card-footer,
.logo-surface,
.logo-actions,
.logo-colors {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.panel-heading {
  margin-bottom: 16px;
}
.panel-heading h2 {
  margin: 0;
  font-size: 16px;
}
.logo-card {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  overflow: hidden;
  margin-bottom: 12px;
}
.logo-card.selected {
  border-color: #4f70e8;
  box-shadow: 0 0 0 1px #4f70e8;
}
.logo-card-preview {
  display: block;
  width: 100%;
  padding: 14px;
  border: 0;
  cursor: pointer;
}
.logo-card img {
  width: 100%;
  display: block;
}
.logo-card-footer {
  padding: 4px 10px;
}
.logo-name {
  text-align: left;
  border: 0;
  background: none;
  cursor: pointer;
  color: var(--text-2);
  overflow-wrap: anywhere;
  padding-block: 5px;
  margin-block: -5px;
}
.checker {
  background-size: 20px 20px;
  background-image: conic-gradient(
    #ffffff08 25%,
    transparent 0 50%,
    #ffffff08 0 75%,
    transparent 0
  );
}
.dark {
  background-color: #182b3d;
}
.light {
  background-color: #d7dde6;
}
.logo-live {
  border-radius: 12px;
  padding: 26px;
  min-height: 160px;
  display: grid;
  place-items: center;
}
.logo-live img {
  width: 100%;
  max-width: 900px;
}
.logo-surface {
  justify-content: flex-end;
  margin: 12px 0 18px;
}
.template-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  margin-bottom: 18px;
}
.template-grid button {
  text-align: left;
  padding: 12px;
  border: 1px solid #dfe5ee;
  background: #fff;
  border-radius: 8px;
  cursor: pointer;
}
.template-grid button.active {
  border-color: #4f70e8;
  background: #f2f5ff;
}
.template-grid strong,
.template-grid small {
  display: block;
}
.template-grid small {
  color: #667085;
  margin-top: 6px;
}
.logo-form {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 16px;
}
.logo-colors {
  grid-column: 1 / -1;
  justify-content: flex-start;
  flex-wrap: wrap;
}
.logo-colors label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #475467;
}
.logo-actions {
  justify-content: flex-start;
  flex-wrap: wrap;
  margin-top: 18px;
}
.logo-actions .el-button + .el-button {
  margin: 0;
}
.logo-actions a {
  margin-left: auto;
}
@media (max-width: 900px) {
  .logo-workspace {
    grid-template-columns: 1fr;
  }
  .logo-library {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
  }
  .logo-library .panel-heading {
    width: 100%;
    margin-bottom: 0;
  }
  .logo-card {
    width: 240px;
    margin-bottom: 0;
  }
}
@media (max-width: 550px) {
  .logo-form,
  .template-grid {
    grid-template-columns: 1fr;
  }
  .logo-live {
    padding: 12px;
    min-height: 120px;
  }
  .logo-card {
    width: 100%;
  }
}
</style>
