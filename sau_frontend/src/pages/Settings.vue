<script setup lang="ts">
import { onBeforeRouteLeave } from "vue-router";
import { computed, onMounted, ref, watch } from "vue";
import { Check, Upload, Delete } from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import { api, post, prefix } from "../api";
import {
  BrowserHelperUnavailable,
  importYouTubeCookiesFromBrowser,
  importQQMusicCookiesFromBrowser,
} from "../browser-cookie-import";
import { act, confirm } from "../state";
import { processingGroups as groups } from "../processing-options";
import WatermarkOptions from "../components/WatermarkOptions.vue";
import LogoOptions from "../components/LogoOptions.vue";
import TrimOptions from "../components/TrimOptions.vue";
import ModelPicker from "../components/ModelPicker.vue";
import "../processing-layout.css";
interface Settings {
  downloadProxy: string;
  youtubeCookieConfigured: boolean;
  youtubeCookieFileName: string;
  videoProcessing: Record<string, any>;
  defaultVideoProcessing: Record<string, any>;
  publishTopicPresets: Record<string, string[]>;
  tools: Record<string, boolean>;
  llm: { baseUrl: string; model: string; apiKeyConfigured: boolean };
  llmProviders: { name: string; baseUrl: string; model: string }[];
  translation: { autoTranslateTitle: boolean };
}
const settings = ref<Settings>({
  downloadProxy: "",
  youtubeCookieConfigured: false,
  youtubeCookieFileName: "",
  videoProcessing: {},
  defaultVideoProcessing: {},
  publishTopicPresets: {},
  tools: {},
  llmProviders: [],
  llm: {
    baseUrl: "https://api.openai.com/v1",
    model: "",
    apiKeyConfigured: false,
  },
  translation: { autoTranslateTitle: true },
});
const apiKey = ref("");
const clearApiKey = ref(false);
const testingTranslation = ref(false);
const savedBase = ref("");
const translationBase = computed(() => settings.value.llm.baseUrl.trim().replace(/\/+$/, ""));
const translationProvider = computed(() =>
  settings.value.llmProviders.find((p) => p.baseUrl === translationBase.value)?.name ??
  settings.value.llmProviders.find((p) => !p.baseUrl)?.name,
);
const hasTranslationKey = computed(() =>
  settings.value.llm.apiKeyConfigured && translationBase.value === savedBase.value,
);
function resetTranslationKey() {
  apiKey.value = "";
  clearApiKey.value = false;
}
function useTranslationProvider(name: string) {
  const preset = settings.value.llmProviders.find((p) => p.name === name);
  if (!preset) return;
  resetTranslationKey();
  settings.value.llm.baseUrl = preset.baseUrl;
  settings.value.llm.model = preset.model;
}
/* 阿里云百炼 Qwen-MT 只能翻译，地址与模型一起填好，省得记 compatible-mode 路径 */
const DASHSCOPE_COMPATIBLE_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1";
const translationOnlyModel = computed(() =>
  settings.value.llm.model.trim().toLowerCase().startsWith("qwen-mt"),
);
function useQwenMtPreset() {
  if (translationBase.value !== DASHSCOPE_COMPATIBLE_BASE) resetTranslationKey();
  settings.value.llm.baseUrl = DASHSCOPE_COMPATIBLE_BASE;
  settings.value.llm.model = "qwen-mt-flash";
  ElMessage.info("已填入百炼兼容地址与 qwen-mt-flash，保存并填写百炼 API 密钥后即可翻译");
}
const loaded = ref(false);
const original = ref("");
const busy = ref(false);
const tab = ref("download");
const advanced = ref<string[]>([]);
const cookieInput = ref<HTMLInputElement>();
const cookieBusy = ref(false);
const qqStatus = ref({ configured: false, status: "未导入" });
onMounted(() =>
  act(async () => {
    qqStatus.value = await api("/settings/qqmusic-cookie");
  }),
);
async function importQQ() {
  cookieBusy.value = true;
  try {
    const cookies = await importQQMusicCookiesFromBrowser();
    qqStatus.value = await post("/settings/qqmusic-cookie/browser", {
      cookies,
    });
    ElMessage.success("QQ 音乐登录态已导入");
  } catch (error) {
    if (error instanceof BrowserHelperUnavailable) helperDialog.value = true;
    else ElMessage.error(error instanceof Error ? error.message : "导入失败");
  } finally {
    cookieBusy.value = false;
  }
}
async function clearQQ() {
  if (await confirm("清除本机保存的 QQ 音乐登录凭据？"))
    await act(async () => {
      await api("/settings/qqmusic-cookie", { method: "DELETE" });
      qqStatus.value = { configured: false, status: "未导入" };
    });
}
const helperDialog = ref(false);
const extensionsUrl = /Edg\//.test(navigator.userAgent)
  ? "edge://extensions"
  : "chrome://extensions";
const presets = ref<{ name: string; tags: string }[]>([]);

function snapshot() {
  return JSON.stringify([
    settings.value.downloadProxy,
    settings.value.videoProcessing,
    settings.value.llm,
    settings.value.translation,
    apiKey.value,
    clearApiKey.value,
    presets.value,
  ]);
}
const dirty = computed(() => loaded.value && original.value !== snapshot());
async function load() {
  const result = await api<Settings>("/settings");
  settings.value = result;
  savedBase.value = translationBase.value;
  apiKey.value = "";
  clearApiKey.value = false;
  loaded.value = true;
  presets.value = Object.entries(result.publishTopicPresets).map(
    ([name, tags]) => ({ name, tags: tags.join("，") }),
  );
  original.value = snapshot();
}
onMounted(() => act(load));
onBeforeRouteLeave(async () =>
  original.value !== snapshot()
    ? confirm("设置尚未保存，确定离开并放弃修改？", "未保存的修改")
    : true,
);
async function save() {
  if (!settings.value) return;
  const names = presets.value.map((p) => p.name.trim());
  if (names.some((n) => !n) || new Set(names).size !== names.length) {
    ElMessage.warning("模板名称不能为空或重复");
    return;
  }
  busy.value = true;
  await act(async () => {
    const body = {
      downloadProxy: settings.value!.downloadProxy,
      videoProcessing: settings.value!.videoProcessing,
      llm: {
        baseUrl: settings.value.llm.baseUrl,
        model: settings.value.llm.model,
        apiKey: apiKey.value,
        clearApiKey: clearApiKey.value,
      },
      translation: settings.value.translation,
      publishTopicPresets: Object.fromEntries(
        presets.value.map((p) => [
          p.name.trim(),
          p.tags
            .split(/[,，\n]/)
            .map((t) => t.trim().replace(/^#/, ""))
            .filter(Boolean),
        ]),
      ),
    };
    await api("/settings", { method: "PUT", body: JSON.stringify(body) });
    await load();
    ElMessage.success("设置已保存");
  });
  busy.value = false;
}
async function testTranslation() {
  if (original.value !== snapshot()) {
    ElMessage.warning("请先保存设置，再测试翻译");
    return;
  }
  testingTranslation.value = true;
  await act(async () => {
    const result = await post<{ title: string }>("/settings/translation/test");
    ElMessage.success("翻译成功：" + result.title);
  });
  testingTranslation.value = false;
}
async function cookie(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (file)
    await act(async () => {
      const form = new FormData();
      form.append("file", file);
      await api("/settings/youtube-cookie", { method: "POST", body: form });
      settings.value!.youtubeCookieConfigured = true;
      settings.value!.youtubeCookieFileName = file.name;
      ElMessage.success("登录凭据已导入，后续下载将使用新凭据");
    });
  if (cookieInput.value) cookieInput.value.value = "";
}
async function importFromBrowser() {
  if (cookieBusy.value) return;
  cookieBusy.value = true;
  try {
    const cookies = await importYouTubeCookiesFromBrowser();
    const result = await post<
      Pick<Settings, "youtubeCookieConfigured" | "youtubeCookieFileName">
    >("/settings/youtube-cookie/browser", { cookies });
    settings.value.youtubeCookieConfigured = result.youtubeCookieConfigured;
    settings.value.youtubeCookieFileName = result.youtubeCookieFileName;
    ElMessage.success("已从当前浏览器导入，后续下载将使用新凭据");
  } catch (error) {
    if (error instanceof BrowserHelperUnavailable) helperDialog.value = true;
    else
      ElMessage.error(
        error instanceof Error ? error.message : "导入失败，请重试",
      );
  } finally {
    cookieBusy.value = false;
  }
}
async function copyExtensionsUrl() {
  try {
    await navigator.clipboard.writeText(extensionsUrl);
    ElMessage.success("扩展管理地址已复制，请粘贴到浏览器地址栏打开");
  } catch {
    ElMessage.info("请手动复制扩展管理地址到浏览器地址栏");
  }
}
function reloadPage() {
  window.location.reload();
}
async function clearCookie() {
  if (await confirm("移除已保存的 YouTube 登录凭据？", "清除登录凭据"))
    await act(async () => {
      await api("/settings/youtube-cookie", { method: "DELETE" });
      settings.value!.youtubeCookieConfigured = false;
      settings.value!.youtubeCookieFileName = "";
    });
}
</script>

<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">偏好设置</div>
      <h1>设置</h1>
      <p>调整下载、处理与常用话题，减少重复操作。</p>
    </div>
    <div class="heading-actions">
      <span class="small" :class="dirty ? 'primary-text' : 'muted'">{{
        dirty ? "有未保存的修改" : "设置已保存"
      }}</span>
      <el-button
        type="primary"
        :icon="Check"
        :loading="busy"
        :disabled="!dirty"
        @click="save"
        >保存设置</el-button
      >
    </div>
  </div>
  <div class="settings-layout">
    <nav class="settings-nav">
      <button
        v-for="item in [
          { key: 'download', label: '下载设置' },
          { key: 'qqmusic', label: 'QQ 音乐' },
          { key: 'translation', label: '大模型与翻译' },
          { key: 'processing', label: '视频处理' },
          { key: 'topics', label: '话题模板' },
        ]"
        :key="item.key"
        :class="{ active: tab === item.key }"
        @click="tab = item.key"
      >
        {{ item.label }}
      </button>
    </nav>
    <section v-if="loaded" class="panel settings-panel">
      <template v-if="tab === 'download'"
        ><div class="section-heading">
          <div>
            <h2>下载设置</h2>
            <span class="muted small">用于 YouTube 与 Telegram 视频下载</span>
          </div>
        </div>
        <el-form label-position="top" class="settings-form"
          ><el-form-item label="下载代理（YouTube / Telegram）"
            ><el-input
              v-model="settings.downloadProxy"
              placeholder="例如：http://127.0.0.1:7890"
              clearable
            />
            <p class="field-hint">
              支持 HTTP、HTTPS 和 SOCKS5。仅用于 YouTube 与
              Telegram；抖音、小红书、快手和视频号始终直连。修改后对新建下载任务生效。
            </p></el-form-item
          ><el-form-item label="YouTube 登录凭据"
            ><div class="cookie-card">
              <span
                class="status-pill"
                :class="
                  settings.youtubeCookieConfigured ? 'succeeded' : 'cancelled'
                "
                ><i></i
                >{{
                  settings.youtubeCookieConfigured ? "已配置" : "未配置"
                }}</span
              >
              <p>
                从当前 Chrome / Edge 一键导入已登录的 YouTube 凭据，也可导入
                Netscape 格式文件。 导入后用于后续下载。
              </p>
              <el-button
                type="primary"
                :icon="Upload"
                :loading="cookieBusy"
                @click="importFromBrowser"
                >一键从当前浏览器导入</el-button
              >
              <el-button
                :icon="Upload"
                :disabled="cookieBusy"
                @click="cookieInput?.click()"
                >导入文件</el-button
              ><el-button link @click="helperDialog = true"
                >安装浏览器助手</el-button
              ><el-button
                v-if="settings.youtubeCookieConfigured"
                :disabled="cookieBusy"
                text
                type="danger"
                @click="clearCookie"
                >清除</el-button
              >
            </div></el-form-item
          ></el-form
        ><input
          ref="cookieInput"
          hidden
          type="file"
          accept=".txt"
          @change="cookie"
        />
        <div class="tools-status">
          <span>本机媒体工具</span
          ><span
            v-for="tool in ['ffmpeg', 'ffprobe']"
            :key="tool"
            :class="settings.tools[tool] ? 'success-text' : 'danger-text'"
            >{{ tool.toUpperCase() }} ·
            {{ settings.tools[tool] ? "可用" : "未安装" }}</span
          >
        </div></template
      >
      <template v-else-if="tab === 'qqmusic'">
        <div class="section-heading">
          <h2>QQ 音乐登录凭据</h2>
          <span class="muted small">{{ qqStatus.status }}</span>
        </div>
        <div class="settings-form">
          <p class="info-box">
            在日常使用的 Chrome / Edge 中登录 QQ
            音乐网页，再点击导入。只读取该浏览器资料中的 QQ
            音乐登录态，保存在本机，用于单曲下载。
          </p>
          <el-button type="primary" :loading="cookieBusy" @click="importQQ"
            >从当前浏览器导入 QQ 音乐登录态</el-button
          >
          <el-button @click="helperDialog = true"
            >安装或更新浏览器助手</el-button
          >
          <el-button
            v-if="qqStatus.configured"
            type="danger"
            plain
            @click="clearQQ"
            >清除登录凭据</el-button
          >
          <p class="muted small field-hint">
            导入成功不代表每首歌曲都能完整下载。音乐库导入会检查实际可获取的音频，登录过期时请重新导入。
          </p>
        </div>
      </template>
      <template v-else-if="tab === 'translation'">
        <div class="section-heading">
          <div>
            <h2>大模型与翻译</h2>
            <router-link to="/agent?tab=settings">配置智能运营助手的模型供应商</router-link>
            <span class="muted small"
              >下载标题自动转为中文，保留原始标题供查看</span
            >
          </div>
        </div>
        <el-form label-position="top" class="settings-form">
          <el-form-item label="模型供应商">
            <el-select :model-value="translationProvider" @change="useTranslationProvider">
              <el-option v-for="p in settings.llmProviders" :key="p.name" :label="p.name" :value="p.name" />
            </el-select>
            <p class="field-hint">选择供应商可填入默认地址和模型。翻译与智能运营分别保存配置。</p>
          </el-form-item>
          <el-form-item label="API 地址"
            ><el-input
              v-model="settings.llm.baseUrl"
              @input="resetTranslationKey"
              placeholder="https://api.openai.com/v1"
            />
            <p v-if="settings.llm.apiKeyConfigured && !hasTranslationKey" class="field-hint">
              地址已更改，保存后原密钥会被移除。如需认证，请重新输入。
            </p>
            <p class="field-hint">
              填写基础地址，系统会追加 /chat/completions。支持兼容 OpenAI Chat Completions
              的服务与本地模型。百炼翻译模型填
              <code>https://dashscope.aliyuncs.com/compatible-mode/v1</code>。
            </p>
            <el-button size="small" @click="useQwenMtPreset"
              >填入阿里云百炼 Qwen-MT 地址</el-button
            ></el-form-item
          >
          <el-form-item label="API 密钥"
            ><el-input
              v-model="apiKey"
              :disabled="clearApiKey"
              type="password"
              show-password
              autocomplete="new-password"
              :placeholder="
                hasTranslationKey
                  ? '已保存，留空保留原密钥'
                  : '本地模型无需密钥时可留空'
              "
            /><el-checkbox
              v-if="hasTranslationKey"
              v-model="clearApiKey"
              >清除已保存的密钥</el-checkbox
            ></el-form-item
          >
          <el-form-item label="模型名称"
            ><ModelPicker
              v-model="settings.llm.model"
              scope="translation"
              :base-url="settings.llm.baseUrl"
              :api-key="apiKey"
              :clear-key="clearApiKey"
              placeholder="填写服务商提供的模型名称"
            />
            <el-tag
              v-if="translationOnlyModel"
              size="small"
              type="warning"
              effect="plain"
              class="model-kind"
              >翻译专用模型 · 不能生成推荐标题</el-tag
            >
            <p class="field-hint">
              翻译专用模型：<code>qwen-mt-plus</code> 质量最好、
              <code>qwen-mt-flash</code> 通用首选、<code>qwen-mt-lite</code>
              最快；只做单轮翻译，需要推荐标题时请换用
              <code>qwen-plus</code> 等通用模型。
            </p></el-form-item
          >
          <el-form-item label="自动翻译视频标题"
            ><el-switch v-model="settings.translation.autoTranslateTitle" />
            <p class="field-hint">
              默认开启。新下载的视频使用中文标题作为文件名和素材标题；未配置模型或翻译失败时保留原标题，视频继续下载。此开关仅控制标题，字幕处理沿用原设置；手动填写的发布文案保持原样。
            </p></el-form-item
          >
          <el-button :loading="testingTranslation" @click="testTranslation"
            >测试已保存的翻译配置</el-button
          >
        </el-form>
      </template>
      <template v-else-if="tab === 'processing'"
        ><div class="section-heading">
          <div>
            <h2>视频处理</h2>
            <span class="muted small">处理后生成新素材，保留原始视频</span>
          </div>
          <el-button
            size="small"
            text
            @click="
              confirm(
                '恢复默认视频处理参数？保存后生效。',
                '恢复默认设置',
              ).then((ok) => {
                if (ok && settings)
                  settings.videoProcessing = {
                    ...settings.defaultVideoProcessing,
                  };
              })
            "
            >恢复默认</el-button
          >
        </div>
        <div class="processing-layout settings-processing-layout">
          <div class="processing-option-card">
            <div class="setting-switch">
              <div
                class="processing-option-label"
                title="下载完成后自动创建视频处理任务"
              >
                <strong>下载后自动处理</strong>
                <span class="processing-option-hint"
                  >下载完成后自动创建视频处理任务</span
                >
              </div>
              <el-switch v-model="settings.videoProcessing.autoProcess" />
            </div>
          </div>
          <div class="processing-option-card">
            <div class="setting-switch">
              <div
                class="processing-option-label"
                title="数量越高，对电脑性能要求越高"
              >
                <strong>同时处理数量</strong>
                <span class="processing-option-hint"
                  >数量越高，对电脑性能要求越高</span
                >
              </div>
              <el-input-number
                v-model="settings.videoProcessing.maxConcurrent"
                :min="1"
                :max="8"
                controls-position="right"
                size="small"
                style="width: 80px; flex: none"
              />
            </div>
          </div>
          <div class="processing-option-card">
            <div class="setting-switch">
              <div
                class="processing-option-label"
                title="显卡加速需要本机具备相应编码支持"
              >
                <strong>处理方式</strong>
                <span class="processing-option-hint"
                  >显卡加速需要本机具备相应编码支持</span
                >
              </div>
              <el-select
                v-model="settings.videoProcessing.hardwareMode"
                style="width: 150px; flex: none"
                size="small"
                ><el-option label="处理器（CPU）" value="cpu" /><el-option
                  label="显卡加速（GPU）"
                  value="gpu"
              /></el-select>
            </div>
          </div>
          <div
            class="processing-option-card processing-option-card-watermark"
            :class="{
              'is-expanded': settings.videoProcessing.watermarkEnabled,
            }"
          >
            <WatermarkOptions v-model="settings.videoProcessing" />
          </div>
          <div
            class="processing-option-card processing-option-card-logo"
            :class="{ 'is-expanded': settings.videoProcessing.logoEnabled }"
          >
            <LogoOptions v-model="settings.videoProcessing" />
          </div>
          <div
            class="processing-option-card processing-option-card-subtitle"
            :class="{ 'is-expanded': settings.videoProcessing.subtitleEnabled }"
          >
            <div class="setting-switch">
              <div class="processing-option-label">
                <strong>语音自动字幕</strong>
                <span class="processing-option-hint">识别语音并烧录到画面，关闭后收起字幕设置</span>
              </div>
              <el-switch v-model="settings.videoProcessing.subtitleEnabled" />
            </div>
            <div v-if="settings.videoProcessing.subtitleEnabled" class="subtitle-settings-row">
              <el-select v-model="settings.videoProcessing.subtitleLanguage" size="small" style="width: 120px">
                <el-option label="自动识别" value="auto" />
                <el-option label="英语" value="en" />
                <el-option label="中文" value="zh" />
              </el-select>
              <el-select v-model="settings.videoProcessing.subtitleDisplayMode" size="small" style="width: 130px">
                <el-option label="中文" value="chinese" />
                <el-option label="英文" value="english" />
                <el-option label="中英双文" value="bilingual" />
              </el-select>
              <el-select v-model="settings.videoProcessing.subtitleTranslationStyle" size="small" style="width: 130px">
                <el-option label="游戏口吻" value="game" />
                <el-option label="直译" value="literal" />
              </el-select>
              <el-select v-model="settings.videoProcessing.subtitleModel" size="small" style="width: 160px">
                <el-option label="快速（tiny.en）" value="tiny.en" />
                <el-option label="平衡（base.en）" value="base.en" />
                <el-option label="准确（small.en）" value="small.en" />
                <el-option label="高准确（medium.en）" value="medium.en" />
              </el-select>
              <el-select v-model="settings.videoProcessing.subtitleFontName" size="small" style="width: 145px">
                <el-option label="Arial" value="Arial" />
                <el-option label="微软雅黑" value="Microsoft YaHei" />
                <el-option label="黑体" value="SimHei" />
                <el-option label="思源黑体" value="Noto Sans CJK SC" />
              </el-select>
              <el-input-number v-model="settings.videoProcessing.subtitleFontSize" :min="10" :max="72" size="small" controls-position="right" aria-label="字幕字号" title="字幕字号" />
              <el-color-picker v-model="settings.videoProcessing.subtitlePrimaryColor" size="small" aria-label="字幕文字颜色" title="字幕文字颜色" />
              <el-color-picker v-model="settings.videoProcessing.subtitleOutlineColor" size="small" aria-label="字幕描边颜色" title="字幕描边颜色" />
              <el-input-number v-model="settings.videoProcessing.subtitleOutlineWidth" :min="0" :max="8" size="small" controls-position="right" aria-label="字幕描边宽度" title="字幕描边宽度" />
              <el-input-number v-model="settings.videoProcessing.subtitleMarginV" :min="0" :max="240" size="small" controls-position="right" aria-label="字幕底部距离" title="字幕底部距离" />
            </div>
          </div>
        </div>
        <el-collapse v-model="advanced" class="processing-collapse"
          ><el-collapse-item title="高级处理参数" name="advanced"
            ><div class="processing-layout">
              <TrimOptions v-model="settings.videoProcessing" />
              <div
                v-for="group in groups"
                :key="group.key"
                class="processing-option-card"
              >
                <div class="setting-switch">
                  <div class="processing-option-label" :title="group.hint">
                    <strong>{{ group.label }}</strong>
                    <span class="processing-option-hint">{{ group.hint }}</span>
                  </div>
                  <el-switch v-model="settings.videoProcessing[group.key]" />
                </div>
                <div
                  v-if="settings.videoProcessing[group.key]"
                  class="parameter-grid"
                >
                  <label v-for="field in group.fields" :key="field.key"
                    ><span>{{ field.label }}</span
                    ><el-input-number
                      v-model="settings.videoProcessing[field.key]"
                      :min="field.min"
                      :max="field.max"
                      :step="field.step"
                      controls-position="right"
                      size="small"
                    /><span>{{ field.unit }}</span></label
                  >
                </div>
              </div>
              <div class="processing-option-card processing-option-card-switch">
                <div class="setting-switch">
                  <div
                    class="processing-option-label"
                    title="为画面添加轻微扫光"
                  >
                    <strong>扫光效果</strong>
                    <span class="processing-option-hint"
                      >为画面添加轻微扫光</span
                    >
                  </div>
                  <el-switch v-model="settings.videoProcessing.lightSweep" />
                </div>
              </div></div></el-collapse-item></el-collapse
      ></template>
      <template v-else
        ><div class="section-heading">
          <div>
            <h2>话题模板</h2>
            <span class="muted small">在发布中心快速填入一组常用话题</span>
          </div>
          <el-button size="small" @click="presets.push({ name: '', tags: '' })"
            >添加模板</el-button
          >
        </div>
        <div v-for="(preset, index) in presets" :key="index" class="preset-row">
          <el-input
            v-model="preset.name"
            placeholder="模板名称"
            aria-label="模板名称"
          /><el-input
            v-model="preset.tags"
            placeholder="话题之间用逗号分隔"
            aria-label="模板话题"
          /><el-button
            :icon="Delete"
            text
            type="danger"
            aria-label="删除模板"
            @click="presets.splice(index, 1)"
          />
        </div>
        <el-empty
          v-if="!presets.length"
          description="还没有话题模板"
          :image-size="60"
      /></template>
    </section>
    <el-skeleton v-else :rows="6" animated class="panel" />
  </div>
  <el-dialog
    v-model="helperDialog"
    title="安装或更新浏览器助手"
    width="min(620px,94vw)"
  >
    <p>
      助手 2.2 支持 YouTube 和 QQ
      音乐。点击对应导入按钮后，读取当前浏览器的登录凭据，无需手动导出文件。
    </p>
    <ol class="helper-steps">
      <li>
        <a :href="prefix + '/settings/browser-helper.zip'" download
          >下载浏览器助手</a
        >，解压到一个固定文件夹。
      </li>
      <li>
        在 Chrome / Edge 地址栏打开 <code>{{ extensionsUrl }}</code>
        <el-button link type="primary" @click="copyExtensionsUrl"
          >复制地址</el-button
        >。
      </li>
      <li>
        开启“开发者模式”，点击“加载已解压的扩展程序”，选择包含 manifest.json
        的文件夹。已安装旧版时，替换原文件夹内容并点击扩展程序的“重新加载”，确认版本为
        2.2.0。
      </li>
      <li>
        在已登录 YouTube 或 QQ
        音乐网页的同一浏览器和个人资料中打开本页，刷新后点击对应的登录态导入按钮。
      </li>
    </ol>
    <p class="muted small">
      YouTube 导入只读取 YouTube / Google 凭据；QQ
      音乐导入只读取音乐登录所需的凭据。两者分别保存在本机。
    </p>
    <template #footer
      ><el-button @click="helperDialog = false">稍后安装</el-button
      ><el-button type="primary" @click="reloadPage"
        >已安装，刷新页面</el-button
      ></template
    >
  </el-dialog>
</template>

<style scoped>
.settings-processing-layout {
  margin: 0 16px;
}
.subtitle-settings-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
}
.helper-steps {
  margin: 18px 0;
  padding-left: 22px;
  line-height: 1.8;
}
.helper-steps li {
  margin: 12px 0;
}
</style>
