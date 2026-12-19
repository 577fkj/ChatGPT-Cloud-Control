<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { api, date, type Network } from "@/api/cloud";
import { useUserStoreHook } from "@/store/modules/user";
import { networkError } from "@/utils/network-error";

defineOptions({ name: "UpstreamSettings" });
const form = reactive<Network>({
  proxy: "",
  upstreamIp: "",
  githubRepo: "577fkj/ChatGPT-Cloud-Control",
  githubBranch: "main",
  githubPath: "rules/catalog.json",
  fetchMissingVersionFromUpstream: true
});
const update = ref<any>({});
const version = ref("");
const busy = ref(false);
const busyAction = ref("");
const loading = ref(false);
const githubToken = ref("");
const clearToken = ref(false);
const password = reactive({ current: "", new: "", confirm: "" });
const changingPassword = ref(false);
async function changePassword() {
  if (password.new.length < 8 || password.new.length > 128) {
    ElMessage.error("新密码需要包含 8 至 128 个字符");
    return;
  }
  if (password.new !== password.confirm) {
    ElMessage.error("两次输入的新密码不一致");
    return;
  }
  changingPassword.value = true;
  try {
    await api("post", "password", {
      currentPassword: password.current,
      newPassword: password.new
    });
    password.current = password.new = password.confirm = "";
    ElMessage.success("密码已修改，请重新登录");
    useUserStoreHook().logOut();
  } finally {
    changingPassword.value = false;
  }
}
async function saveSettings() {
  const result = await api<Network>("put", "settings", {
    ...form,
    ...(githubToken.value ? { githubToken: githubToken.value } : {}),
    clearGitHubToken: clearToken.value
  });
  Object.assign(form, result);
  githubToken.value = "";
  clearToken.value = false;
}
async function load() {
  loading.value = true;
  try {
    const [settings, status] = await Promise.all([
      api("get", "settings"),
      api("get", "status")
    ]);
    Object.assign(form, settings);
    update.value = status.update;
    version.value = status.catalogVersion;
  } finally {
    loading.value = false;
  }
}
async function save() {
  if (busy.value) return;
  busyAction.value = "save";
  busy.value = true;
  try {
    await saveSettings();
    ElMessage.success("已保存");
  } finally {
    busy.value = false;
    busyAction.value = "";
  }
}
async function check(apply: boolean) {
  if (busy.value) return;
  busyAction.value = apply ? "update" : "check";
  busy.value = true;
  try {
    await saveSettings();
    update.value = await api(
      "post",
      "rules/check-update",
      { apply },
      { silent: true }
    );
    if (apply) {
      version.value = update.value.currentVersion;
      ElMessage.success("规则目录已更新");
    }
  } catch (error) {
    update.value = {
      ...update.value,
      checkedAt: Date.now() / 1000,
      error: networkError(error)
    };
  } finally {
    busy.value = false;
    busyAction.value = "";
  }
}
onMounted(() => load().catch(() => {}));
</script>

<template>
  <el-card v-loading="loading" shadow="never" class="settings-card">
    <el-form label-position="top" :disabled="busy || loading">
      <el-form-item label="代理地址"
        ><el-input
          v-model="form.proxy"
          placeholder="http://127.0.0.1:7890"
          clearable
      /></el-form-item>
      <el-form-item label="上游 IP"
        ><el-input v-model="form.upstreamIp" clearable
      /></el-form-item>
      <el-form-item label="缺少版本配置时从上游获取并保存">
        <el-switch v-model="form.fetchMissingVersionFromUpstream" />
      </el-form-item>
      <el-divider content-position="left">GitHub 规则目录</el-divider>
      <el-form-item label="仓库"
        ><el-input v-model="form.githubRepo" placeholder="owner/repo"
      /></el-form-item>
      <div class="github-fields">
        <el-form-item label="分支"
          ><el-input v-model="form.githubBranch" /></el-form-item
        ><el-form-item label="文件路径"
          ><el-input v-model="form.githubPath"
        /></el-form-item>
      </div>
      <el-form-item label="GitHub Token">
        <el-input
          v-model="githubToken"
          type="password"
          show-password
          autocomplete="new-password"
          :placeholder="
            form.githubTokenSet && !clearToken
              ? '已保存，输入可替换'
              : '输入 Token'
          "
          @input="clearToken = false"
        />
      </el-form-item>
      <el-checkbox
        v-if="form.githubTokenSet"
        v-model="clearToken"
        @change="githubToken = ''"
        >删除已保存的 Token</el-checkbox
      >
      <div class="actions">
        <el-button type="primary" :loading="busyAction === 'save'" @click="save"
          >保存</el-button
        ><el-button
          :loading="busyAction === 'check'"
          :disabled="!form.githubRepo"
          @click="check(false)"
          >检查更新</el-button
        ><el-button
          v-if="update.available"
          :loading="busyAction === 'update'"
          @click="check(true)"
          >更新规则目录</el-button
        >
      </div>
    </el-form>
    <el-descriptions :column="1" class="version-info">
      <el-descriptions-item label="本地版本">{{
        version
      }}</el-descriptions-item><el-descriptions-item
        v-if="update.remoteVersion"
        label="远程版本"
        >{{ update.remoteVersion }}</el-descriptions-item
      >
      <el-descriptions-item label="最近检查">{{
        date(update.checkedAt)
      }}</el-descriptions-item><el-descriptions-item label="自动检查"
        >每 6 小时</el-descriptions-item
      >
    </el-descriptions>
    <pre v-if="update.error" class="update-error">{{ update.error }}</pre>
  </el-card>
  <el-card shadow="never" class="settings-card password-card">
    <template #header>修改密码</template>
    <el-form
      label-position="top"
      :disabled="changingPassword"
      @submit.prevent="changePassword"
    >
      <el-form-item label="当前密码"
        ><el-input
          v-model="password.current"
          type="password"
          show-password
          autocomplete="current-password"
      /></el-form-item>
      <el-form-item label="新密码"
        ><el-input
          v-model="password.new"
          type="password"
          show-password
          autocomplete="new-password"
          maxlength="128"
      /></el-form-item>
      <el-form-item label="确认新密码"
        ><el-input
          v-model="password.confirm"
          type="password"
          show-password
          autocomplete="new-password"
          maxlength="128"
      /></el-form-item>
      <el-button type="primary" native-type="submit" :loading="changingPassword"
        >修改密码</el-button
      >
    </el-form>
  </el-card>
</template>

<style scoped>
.settings-card {
  max-width: 780px;
}
.password-card {
  margin-top: 20px;
}
.github-fields {
  display: grid;
  grid-template-columns: 1fr 2fr;
  gap: 20px;
}
.version-info {
  margin-top: 28px;
}
.actions {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
.actions .el-button + .el-button {
  margin-left: 0;
}
.update-error {
  margin-top: 16px;
  max-height: 400px;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  color: var(--el-color-danger);
}
</style>
