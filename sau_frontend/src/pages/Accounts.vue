<script setup lang="ts">
import { computed, ref } from "vue";
import { Plus, Search, Refresh, User, PriceTag } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, post, type Account } from "../api";
import {
  accountLogin,
  act,
  confirm,
  drawerTask,
  isActive,
  platformNames,
  refresh,
  state,
} from "../state";
import PlatformLogo from "../components/PlatformLogo.vue";
const query = ref(""),
  platform = ref(0),
  dialog = ref(false),
  busy = ref(false);
const name = ref(""),
  newPlatform = ref(3);
const cookieInput = ref<HTMLInputElement>();
const importTarget = ref<Account | null>(null);
const tagTarget = ref<Account | null>(null);
const tagDraft = ref<string[]>([]);
const tagText = ref("");
const tagBusy = ref(false);
const visible = computed(() =>
  state.accounts.filter(
    (a) =>
      (!platform.value || a.type === platform.value) &&
      a.userName.toLowerCase().includes(query.value.toLowerCase()),
  ),
);
const valid = computed(
  () => state.accounts.filter((a) => a.status === 1).length,
);
/** 已有话题汇总，作为编辑时的候选，减少重复输入。 */
const tagSuggestions = computed(() =>
  [...new Set(state.accounts.flatMap((a) => a.tags || []))].sort((a, b) =>
    a.localeCompare(b, "zh-Hans-CN"),
  ),
);
const busyAccount = (id: number) =>
  state.tasks.some((t) => t.account_id === id && isActive(t));
const tagTitle = (account: Account) =>
  account.tags?.length
    ? account.tags.map((tag) => `#${tag}`).join(" ")
    : "点击设置：勾选账号时自动带入的话题";
function editTags(account: Account) {
  tagTarget.value = account;
  tagDraft.value = [...(account.tags || [])];
  tagText.value = "";
}
function addTag() {
  const tag = tagText.value.trim().replace(/^#+/, "").trim();
  if (!tag) return;
  if (!tagDraft.value.includes(tag)) tagDraft.value.push(tag);
  tagText.value = "";
}
function toggleTag(tag: string) {
  const index = tagDraft.value.indexOf(tag);
  if (index >= 0) tagDraft.value.splice(index, 1);
  else tagDraft.value.push(tag);
}
function popTag() {
  tagDraft.value.pop();
}
async function saveTags() {
  const target = tagTarget.value;
  if (!target) return;
  tagBusy.value = true;
  await act(async () => {
    await api(`/accounts/${target.id}/tags`, {
      method: "PUT",
      body: JSON.stringify({ tags: tagDraft.value }),
    });
    tagTarget.value = null;
    await refresh();
    ElMessage.success(
      tagDraft.value.length
        ? `已保存 ${tagDraft.value.length} 个话题，勾选该账号时会自动带入`
        : "已清空该账号的话题",
    );
  });
  tagBusy.value = false;
}
async function create() {
  if (!name.value.trim()) {
    ElMessage.warning("请输入账号名称");
    return;
  }
  busy.value = true;
  await act(async () => {
    const account = await post<Account>("/accounts", {
      platform: newPlatform.value,
      name: name.value.trim(),
    });
    dialog.value = false;
    name.value = "";
    await refresh();
    await accountLogin(account);
  });
  busy.value = false;
}
async function check(account: Account) {
  await act(async () => {
    const result = await post<{ id: string }>(`/accounts/${account.id}/check`);
    drawerTask.value = result.id;
    await refresh();
  });
}
async function rename(account: Account) {
  const result = await ElMessageBox.prompt(
    "为账号设置容易识别的名称",
    "修改账号名称",
    {
      inputValue: account.userName,
      inputValidator: (value) => !!value?.trim() || "请输入账号名称",
      confirmButtonText: "保存",
      cancelButtonText: "取消",
    },
  ).catch(() => null);
  if (result)
    await act(async () => {
      await api(`/accounts/${account.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name: result.value, platform: account.type }),
      });
      await refresh();
    });
}
async function remove(account: Account) {
  if (
    await confirm(
      `删除“${account.userName}”及其本机登录凭据？平台上的账号和内容不会被删除。`,
      "删除账号",
    )
  )
    await act(async () => {
      await api(`/accounts/${account.id}`, { method: "DELETE" });
      await refresh();
    });
}
async function command(value: string, account: Account) {
  if (value === "rename") return rename(account);
  if (value === "delete") return remove(account);
  if (value === "headed") return accountLogin(account, true);
  if (value === "import") {
    importTarget.value = account;
    cookieInput.value?.click();
    return;
  }
  await act(async () => {
    const data = await api<Record<string, unknown>>(
      `/accounts/${account.id}/cookie`,
    );
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `account-${account.id}.json`;
    link.click();
    URL.revokeObjectURL(url);
  });
}
async function importCookie(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (file && importTarget.value)
    await act(async () => {
      const form = new FormData();
      form.append("file", file);
      const result = await api<{ id: string }>(
        `/accounts/${importTarget.value!.id}/cookie`,
        { method: "POST", body: form },
      );
      drawerTask.value = result.id;
      await refresh();
    });
  if (cookieInput.value) cookieInput.value.value = "";
}
</script>

<template>
  <div class="page-heading">
    <div>
      <h1>账号管理</h1>
      <p>
        {{ state.accounts.length }} 个账号 ·
        <span class="success-text">{{ valid }} 个登录有效</span>
        <template v-if="state.accounts.length - valid">
          · <span class="danger-text">{{
            state.accounts.length - valid
          }}</span> 个需要登录 </template
        >· 凭据仅保存在本机
      </p>
    </div>
    <el-button type="primary" :icon="Plus" @click="dialog = true"
      >添加账号</el-button
    >
  </div>
  <section class="panel">
    <div class="filter-bar">
      <el-input
        v-model="query"
        :prefix-icon="Search"
        placeholder="搜索账号名称"
        clearable
        class="search-field"
      /><el-select v-model="platform" style="width: 140px"
        ><el-option label="全部平台" :value="0" /><el-option
          v-for="(label, id) in platformNames"
          :key="id"
          :label="label"
          :value="Number(id)"
      /></el-select>
    </div>
    <el-table :data="visible" row-key="id" height="100%"
      ><el-table-column label="账号" min-width="240"
        ><template #default="{ row }"
          ><div class="account-cell">
            <PlatformLogo :platform="row.type" />
            <strong class="ellipsis">{{ row.userName }}</strong>
            <span class="source-tag">{{ platformNames[row.type] }}</span>
            <span v-if="busyAccount(row.id)" class="source-tag processed"
              >任务处理中</span
            >
          </div></template
        ></el-table-column
      ><el-table-column label="登录状态" width="112"
        ><template #default="{ row }"
          ><span
            class="status-pill"
            :class="row.status === 1 ? 'succeeded' : 'interrupted'"
            ><i></i>{{ row.status === 1 ? "登录有效" : "需要登录" }}</span
          ></template
        ></el-table-column
      ><el-table-column label="主题标签" min-width="220"
        ><template #default="{ row }"
          ><button
            class="topic-cell"
            :title="tagTitle(row)"
            @click="editTags(row)"
          >
            <template v-if="row.tags?.length"
              ><span v-for="tag in row.tags.slice(0, 2)" :key="tag" class="topic-pill"
                >#{{ tag }}</span
              ><span v-if="row.tags.length > 2" class="topic-more"
                >+{{ row.tags.length - 2 }}</span
              ></template
            ><span v-else class="muted small">未设置</span>
          </button></template
        ></el-table-column
      ><el-table-column label="操作" width="272" fixed="right"
        ><template #default="{ row }"
          ><div class="row-actions">
            <el-button
              link
              type="primary"
              :disabled="busyAccount(row.id)"
              @click="accountLogin(row)"
              >{{ row.status === 1 ? "重新登录" : "扫码登录" }}</el-button
            ><el-button
              link
              :disabled="busyAccount(row.id)"
              @click="check(row)"
              >检查状态</el-button
            ><el-button link @click="editTags(row)">话题</el-button
            ><el-dropdown
              trigger="click"
              @command="(value: string) => command(value, row)"
              ><el-button link>更多</el-button
              ><template #dropdown
                ><el-dropdown-menu
                  ><el-dropdown-item command="rename"
                    >修改名称</el-dropdown-item
                  ><el-dropdown-item
                    command="headed"
                    :disabled="busyAccount(row.id)"
                    >打开浏览器登录</el-dropdown-item
                  ><el-dropdown-item
                    command="import"
                    :disabled="busyAccount(row.id)"
                    >导入登录凭据</el-dropdown-item
                  ><el-dropdown-item command="export"
                    >导出登录凭据</el-dropdown-item
                  ><el-dropdown-item
                    command="delete"
                    :disabled="busyAccount(row.id)"
                    divided
                    >删除账号</el-dropdown-item
                  ></el-dropdown-menu
                ></template
              ></el-dropdown
            >
          </div></template
        ></el-table-column
      ><template #empty
        ><el-empty
          :description="
            state.accounts.length
              ? '没有符合筛选条件的账号'
              : '还没有账号，添加一个开始发布吧'
          "
          :image-size="64"
          ><el-button
            v-if="!state.accounts.length"
            type="primary"
            @click="dialog = true"
            >添加第一个账号</el-button
          ><el-button
            v-else
            @click="
              query = '';
              platform = 0;
            "
            >重置筛选</el-button
          ></el-empty
        ></template
      ></el-table
    >
  </section>
  <input
    ref="cookieInput"
    type="file"
    accept=".json"
    hidden
    @change="importCookie"
  />
  <el-dialog v-model="dialog" title="添加创作账号" width="500px"
    ><el-form label-position="top" @submit.prevent="create"
      ><el-form-item label="选择平台"
        ><div class="platform-choices">
          <button
            v-for="(label, id) in platformNames"
            :key="id"
            type="button"
            :class="{ active: newPlatform === Number(id) }"
            @click="newPlatform = Number(id)"
          >
            <PlatformLogo :platform="Number(id)" />{{ label }}
          </button>
        </div></el-form-item
      ><el-form-item label="账号名称" required
        ><el-input
          v-model="name"
          maxlength="80"
          placeholder="例如：品牌主账号、我的生活号"
          @keyup.enter="create"
      /></el-form-item>
      <div class="info-box">
        名称用于本机识别。下一步使用对应平台 App 扫码完成登录。
      </div></el-form
    ><template #footer
      ><el-button @click="dialog = false">取消</el-button
      ><el-button type="primary" :loading="busy" @click="create"
        >添加并登录</el-button
      ></template
    ></el-dialog
  >
  <el-dialog
    :model-value="!!tagTarget"
    :title="`主题标签 · ${tagTarget?.userName || ''}`"
    width="520px"
    class="tag-dialog"
    @update:model-value="(value: boolean) => !value && (tagTarget = null)"
  >
    <p class="muted small tag-hint">
      在发布页勾选该账号时，这些话题会自动填入文案的话题框（只追加，不覆盖已有话题）。
    </p>
    <el-input
      v-model="tagText"
      maxlength="40"
      placeholder="输入话题后按回车添加，例如：宠物日常"
      @keyup.enter="addTag"
      @keydown.delete="tagText || popTag()"
    >
      <template #append
        ><el-button :disabled="!tagText.trim()" @click="addTag"
          >添加</el-button
        ></template
      >
    </el-input>
    <div v-if="tagSuggestions.length" class="tag-suggest">
      <span class="muted small">账号里用过</span>
      <button
        v-for="tag in tagSuggestions.slice(0, 12)"
        :key="tag"
        type="button"
        class="tag-chip"
        :class="{ active: tagDraft.includes(tag) }"
        @click="toggleTag(tag)"
      >
        #{{ tag }}
      </button>
    </div>
    <div class="tag-selected">
      <span class="muted small">已选 {{ tagDraft.length }} 个</span>
      <div class="tag-selected-list">
        <span v-for="(tag, index) in tagDraft" :key="tag" class="topic-pill">
          #{{ tag }}<button
            type="button"
            :aria-label="`移除话题 ${tag}`"
            @click="tagDraft.splice(index, 1)"
          >
            ×
          </button>
        </span>
        <span v-if="!tagDraft.length" class="muted small"
          >还没有话题，勾选该账号时不会带入内容</span
        >
      </div>
    </div>
    <template #footer
      ><el-button @click="tagTarget = null">取消</el-button
      ><el-button type="primary" :loading="tagBusy" @click="saveTags"
        >保存</el-button
      ></template
    >
  </el-dialog>
</template>
