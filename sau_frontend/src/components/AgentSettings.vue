<script setup lang="ts">
import { computed } from "vue";
import { ElMessage } from "element-plus";
import { api, type Account } from "../api";
import type { Config } from "../automation";
import ModelPicker from "./ModelPicker.vue";

const config = defineModel<Config>({ required: true });
const props = defineProps<{ accounts: Account[] }>();
const emit = defineEmits<{ save: [test: boolean] }>();
const selectedProvider = computed(() =>
  config.value.providers.find((p) => p.id === config.value.provider),
);
const sameEndpoint = computed(
  () =>
    config.value.base_url.trim().replace(/\/+$/, "") ===
    selectedProvider.value?.base_url,
);
function resetKey() {
  config.value.api_key = "";
  config.value.clear_key = false;
}
function changeProvider() {
  const profile = selectedProvider.value;
  if (!profile) return;
  config.value.model = profile.model;
  config.value.base_url = profile.base_url;
  resetKey();
}
const scheduleTimesText = computed({
  get: () => (config.value.schedule_times || []).join(", "),
  set: (value: string) => {
    config.value.schedule_times = value
      .split(/[，,\s]+/)
      .map((item) => item.trim())
      .filter(Boolean);
  },
});
const usage = computed(() => config.value.usage || {
  calls: config.value.used,
  input_tokens: 0,
  output_tokens: 0,
  by_purpose: [],
});
async function setAutomation(account: Account, enabled: boolean) {
  try {
    const saved = await api<Account>(`/accounts/${account.id}/automation`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    });
    account.automation_enabled = saved.automation_enabled;
    ElMessage.success(enabled ? "已允许该账号真实发布" : "已关闭该账号真实发布");
  } catch {
    // api() already displays the server error
  }
}
function persistAutomation(account: Account) {
  void setAutomation(account, Boolean(account.automation_enabled));
}
</script>

<template>
  <section class="panel card settings">
    <h2>助手模型</h2>
    <p class="muted">
      保存后，对话、选题和文案生成都会使用所选服务。该服务会收到对话、标题、简介、账号显示名称和偏好等文本。视频和账号登录凭据保留在本机。
    </p>
    <el-form label-position="top">
      <el-form-item label="模型供应商">
        <el-select v-model="config.provider" @change="changeProvider">
          <el-option
            v-for="p in config.providers"
            :key="p.id"
            :label="p.name"
            :value="p.id"
          />
        </el-select>
        <span
          v-if="config.provider === 'deepseek_harness' && !config.installed"
          class="error"
        >
          未安装 Harness SDK。可运行 bash start.sh --agent 或选择其他供应商。
        </span>
      </el-form-item>
      <el-form-item label="API 基础地址">
        <el-input
          v-model="config.base_url"
          :disabled="config.provider === 'deepseek_harness'"
          placeholder="例如 http://127.0.0.1:11434/v1"
          @input="resetKey"
        />
        <span v-if="selectedProvider?.has_key && !sameEndpoint" class="error">
          地址已更改，保存后原密钥会被移除。如需认证，请重新输入。
        </span>
        <span v-else-if="config.provider !== 'deepseek_harness'" class="muted">
          使用 OpenAI 兼容接口，系统会自动追加 /chat/completions。
        </span>
      </el-form-item>
      <el-form-item label="API Key"
        ><el-input
          type="password"
          show-password
          autocomplete="new-password"
          :disabled="config.clear_key"
          v-model="config.api_key"
          :placeholder="
            selectedProvider?.has_key && sameEndpoint
              ? '已保存，留空保留原密钥'
              : config.provider === 'custom'
                ? '服务无需认证时可留空'
                : '请输入所选供应商的 API Key'
          "
        /><el-checkbox
          v-if="selectedProvider?.has_key && sameEndpoint"
          v-model="config.clear_key"
          >清除已保存密钥</el-checkbox
        ></el-form-item
      >
      <el-form-item label="模型名称或接入点 ID">
        <ModelPicker
          v-model="config.model"
          scope="agent"
          :provider="config.provider"
          :base-url="config.base_url"
          :api-key="config.api_key"
          :clear-key="config.clear_key"
          :placeholder="
            config.provider === 'volcengine'
              ? '填写方舟模型 ID 或 ep- 开头的接入点 ID'
              : '填写供应商提供的通用对话模型名称'
          "
        />
      </el-form-item>
      <el-form-item label="长期运营偏好"
        ><el-input
          v-model="config.preferences"
          type="textarea"
          :rows="3"
          maxlength="2000"
          placeholder="目标受众、选题偏好、文案语气等。清空后保存可移除偏好。"
      /></el-form-item>
      <div class="actions">
        <el-form-item :label="'每日模型轮次上限 · 已用 ' + config.used"
          ><el-input-number v-model="config.daily_calls" :min="1" :max="5000"
        /></el-form-item>
        <el-form-item label="预留磁盘空间（MB）"
          ><el-input-number v-model="config.reserve_mb" :min="100"
        /></el-form-item>
        <el-form-item label="每账号每日发布上限"
          ><el-input-number v-model="config.daily_publish_limit" :min="1" :max="3"
        /></el-form-item>
      </div>
      <el-divider content-position="left">排程与安全</el-divider>
      <div class="schedule-grid">
        <el-form-item label="模拟运行">
          <el-switch v-model="config.simulation" active-text="开启" inactive-text="关闭" />
          <span class="muted">开启时只生成模拟回执，不读取平台 Cookie</span>
        </el-form-item>
        <el-form-item label="审核通过后自动排程">
          <el-switch v-model="config.schedule_enabled" active-text="开启" inactive-text="关闭" />
        </el-form-item>
        <el-form-item label="发布时间（上海时间，逗号分隔）">
          <el-input v-model="scheduleTimesText" placeholder="07:30, 17:30" />
        </el-form-item>
      </div>
      <el-divider content-position="left">模型消耗</el-divider>
      <p class="muted">
        今日 {{ usage.calls }} 次 · 输入 {{ usage.input_tokens }} tokens · 输出
        {{ usage.output_tokens }} tokens · 费用
        {{ Number(usage.estimated_cost || 0).toFixed(4) }}
      </p>
      <div v-if="usage.by_purpose?.length" class="usage-list">
        <div v-for="item in usage.by_purpose" :key="item.purpose" class="usage-row">
          <span>{{ item.purpose }}</span>
          <span>{{ item.calls }} 次 · {{ item.input_tokens + item.output_tokens }} tokens · {{ item.elapsed_ms }} ms</span>
        </div>
      </div>
      <el-divider content-position="left">账号真实发布权限</el-divider>
      <p class="muted">每个账号单独控制。关闭后审核仍可排程，但发布任务只生成模拟回执。</p>
      <div v-if="props.accounts.length" class="account-list">
        <div v-for="account in props.accounts" :key="account.id" class="account-row">
          <span>{{ account.platform }} · {{ account.userName }}</span>
          <el-switch
            v-model="account.automation_enabled"
            :disabled="account.status !== 1"
            active-text="真实发布"
            inactive-text="模拟"
            @change="persistAutomation(account)"
          />
        </div>
      </div>
      <p v-else class="muted">尚未配置平台账号</p>
      <el-button type="primary" @click="emit('save', false)">保存设置</el-button
      ><el-button @click="emit('save', true)">保存并测试连接</el-button>
    </el-form>
  </section>
</template>
<style scoped>
.settings {
  max-width: 770px;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
.schedule-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 12px;
}
.schedule-grid .el-form-item:last-child {
  grid-column: 1 / -1;
}
.usage-list,
.account-list {
  display: grid;
  gap: 8px;
  margin-bottom: 14px;
}
.usage-row,
.account-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 10px;
  background: var(--surface-2);
  border-radius: 6px;
}
.error {
  color: var(--danger);
}
@media (max-width: 650px) {
  .schedule-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .schedule-grid .el-form-item:last-child {
    grid-column: auto;
  }
}
</style>
