<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { api, date, download, type ReplayReview } from "@/api/cloud";
import ReplayReviewPanel from "@/views/cloud/replay-review.vue";
import JsonEditor from "@/components/JsonEditor/index.vue";
import { networkError } from "@/utils/network-error";

defineOptions({ name: "Welcome" });
const rows = ref<any[]>([]);
const versions = ref<{ version: string; count: number; lastSeen: number }[]>(
  []
);
const version = ref("");
const retention = ref(10);
const status = ref<any>({ counts: {} });
const loading = ref(false);
const errorDialog = ref(false);
const errorText = ref("");
const openingDetail = ref("");
const openingReplay = ref(0);
const deletingRequest = ref(0);
const deletingVersion = ref("");
const exportingHar = ref(false);
const savingRetention = ref(false);
let refreshSequence = 0;
let refreshing = false;
const detail = ref<any>();
const drawer = ref(false);
const detailTab = ref("decoded");
const replayDialog = ref(false);
const replayId = ref(0);
const replaying = ref(false);
const proxy = ref("");
const upstreamIp = ref("");
const review = ref<ReplayReview>();
const reviewDialog = ref(false);
const replayMode = ref("replace");
const newVersion = ref("");
const newName = ref("");
const newEnabled = ref(true);
let timer: ReturnType<typeof setInterval>;
function interacting() {
  return (
    drawer.value ||
    replayDialog.value ||
    reviewDialog.value ||
    errorDialog.value ||
    openingDetail.value ||
    openingReplay.value ||
    deletingRequest.value ||
    deletingVersion.value ||
    exportingHar.value ||
    savingRetention.value ||
    document.activeElement?.matches("input, textarea, [contenteditable=true]")
  );
}
function retainRows<T extends Record<string, any>>(
  current: T[],
  incoming: T[],
  key: string
): T[] {
  const existing = new Map(current.map(row => [row[key], row]));
  return incoming.map(row => {
    const previous = existing.get(row[key]);
    return previous ? Object.assign(previous, row) : row;
  });
}
async function refresh(background = false) {
  if (background && (refreshing || interacting())) return;
  const sequence = ++refreshSequence;
  const selectedVersion = version.value;
  refreshing = true;
  if (!background) loading.value = true;
  try {
    const result = await Promise.all([
      selectedVersion
        ? api(
            "get",
            "requests",
            { version: selectedVersion },
            { silent: background }
          )
        : Promise.resolve([]),
      api("get", "status", undefined, { silent: background }),
      api("get", "request-versions", undefined, { silent: background }),
      api("get", "request-retention", undefined, { silent: background })
    ]);
    if (
      sequence !== refreshSequence ||
      selectedVersion !== version.value ||
      (background && interacting())
    )
      return;
    rows.value = retainRows(rows.value, result[0], "id");
    status.value = result[1];
    versions.value = retainRows(versions.value, result[2].items, "version");
    retention.value = result[3].perVersion;
  } finally {
    if (sequence === refreshSequence) {
      loading.value = false;
      refreshing = false;
    }
  }
}
async function selectVersion(value: string) {
  if (deletingVersion.value) return;
  version.value = value;
  rows.value = [];
  await refresh();
}
function showError(value: any) {
  errorText.value = networkError(value);
  errorDialog.value = true;
}
async function saveRetention(value: number) {
  if (savingRetention.value) return;
  savingRetention.value = true;
  try {
    await api("put", "request-retention", { perVersion: value });
    await refresh();
  } catch {
  } finally {
    savingRetention.value = false;
  }
}
async function showDetail(row: any, tab = "decoded") {
  if (openingDetail.value) return;
  openingDetail.value = `${row.id}/${tab}`;
  try {
    detail.value = await api("get", `requests/${row.id}`);
    detailTab.value = tab;
    drawer.value = true;
  } catch {
  } finally {
    openingDetail.value = "";
  }
}
async function removeRequest(row: any) {
  if (deletingRequest.value) return;
  try {
    await ElMessageBox.confirm("删除此客户端记录？", "删除客户端记录", {
      type: "warning",
      confirmButtonText: "删除",
      cancelButtonText: "取消"
    });
  } catch {
    return;
  }
  deletingRequest.value = row.id;
  try {
    await api("delete", `requests/${row.id}`);
    await refresh();
  } catch {
  } finally {
    deletingRequest.value = 0;
  }
}
async function removeVersion(row: any) {
  if (deletingVersion.value) return;
  const label = row.version === "unknown" ? "未知版本" : row.version;
  try {
    await ElMessageBox.confirm(
      `删除客户端版本“${label}”及其 ${row.count} 条请求记录？`,
      "删除客户端版本",
      { type: "warning", confirmButtonText: "删除", cancelButtonText: "取消" }
    );
  } catch {
    return;
  }
  deletingVersion.value = row.version;
  try {
    await api("delete", `request-versions/${encodeURIComponent(row.version)}`);
    await refresh();
  } catch {
  } finally {
    deletingVersion.value = "";
  }
}
async function openReplay(row: any) {
  if (openingReplay.value) return;
  openingReplay.value = row.id;
  try {
    const network = await api("get", "settings");
    proxy.value = network.proxy;
    upstreamIp.value = network.upstreamIp;
    replayId.value = row.id;
    replayMode.value = "replace";
    newVersion.value = row.clientVersion === "unknown" ? "" : row.clientVersion;
    newName.value = `版本 ${newVersion.value}`;
    newEnabled.value = true;
    replayDialog.value = true;
  } catch {
  } finally {
    openingReplay.value = 0;
  }
}
async function replay() {
  if (replaying.value) return;
  replaying.value = true;
  try {
    const result = await api(
      "post",
      `requests/${replayId.value}/replay`,
      {
        proxy: proxy.value,
        upstreamIp: upstreamIp.value,
        mode: replayMode.value,
        version: newVersion.value,
        name: newName.value,
        enabled: newEnabled.value
      },
      { silent: true }
    );
    if (result.created) {
      ElMessage.success("已新增版本配置");
    } else {
      review.value = result.review;
      reviewDialog.value = true;
      ElMessage.success("已获取云端配置");
    }
    replayDialog.value = false;
    await refresh();
  } catch (error) {
    showError(error);
    await refresh();
  } finally {
    replaying.value = false;
  }
}
async function discardReview() {
  const current = review.value;
  if (!current) return;
  review.value = undefined;
  await api(
    "delete",
    `replay-review?reviewId=${encodeURIComponent(current.id)}`,
    undefined,
    { silent: true }
  ).catch(() => {});
}
async function exportHar() {
  if (exportingHar.value) return;
  exportingHar.value = true;
  try {
    await download("requests/export-har", "client-requests.har", {
      version: version.value
    });
  } catch {
  } finally {
    exportingHar.value = false;
  }
}
async function applied() {
  review.value = undefined;
  reviewDialog.value = false;
  await refresh();
}
function originalBody() {
  return detail.value ? atob(detail.value.bodyBase64) : "";
}
onMounted(() => {
  refresh().catch(() => {});
  timer = setInterval(() => {
    refresh(true).catch(() => {});
  }, 5000);
});
onUnmounted(() => {
  clearInterval(timer);
  const current = review.value;
  if (current) {
    void api(
      "delete",
      `replay-review?reviewId=${encodeURIComponent(current.id)}`,
      undefined,
      { silent: true }
    ).catch(() => {});
  }
});
</script>

<template>
  <div>
    <div class="counts">
      <el-card
        v-for="[key, title] in [
          ['feature_gates', '功能开关'],
          ['dynamic_configs', '动态配置'],
          ['layer_configs', '层配置']
        ]"
        :key="key"
        shadow="never"
      >
        <span>{{ title }}</span><strong>{{
          (status.counts[key] ?? 0).toLocaleString()
        }}</strong>
      </el-card>
    </div>
    <el-card shadow="never">
      <template #header>
        <div class="toolbar">
          <div class="version-heading">
            <el-button v-if="version" @click="selectVersion('')"
              >返回版本列表</el-button
            >
            <span>{{
              version
                ? version === "unknown"
                  ? "未知版本"
                  : version
                : "客户端版本"
            }}</span>
          </div>
          <div>
            <span>每个版本保留</span
            ><el-input-number
              v-model="retention"
              aria-label="每个版本保留"
              :min="1"
              :max="1000"
              :disabled="savingRetention"
              style="width: 125px; margin: 0 12px"
              @change="saveRetention"
            />
            <el-button :loading="loading" @click="refresh()">刷新</el-button
            ><el-button
              type="primary"
              :loading="exportingHar"
              @click="exportHar"
              >导出 HAR</el-button
            >
          </div>
        </div>
      </template>
      <el-table
        v-if="!version"
        :data="versions"
        row-key="version"
        @row-click="row => selectVersion(row.version)"
      >
        <el-table-column label="客户端版本" min-width="180"
          ><template #default="{ row }">{{
            row.version === "unknown" ? "未知版本" : row.version
          }}</template></el-table-column
        >
        <el-table-column label="最后收到时间" min-width="200"
          ><template #default="{ row }">{{
            date(row.lastSeen)
          }}</template></el-table-column
        >
        <el-table-column label="请求数量" prop="count" width="140" />
        <el-table-column label="操作" width="180"
          ><template #default="{ row }"
            ><el-button
              link
              type="primary"
              :disabled="!!deletingVersion"
              @click.stop="selectVersion(row.version)"
              >查看请求</el-button
            ><el-button
              link
              type="danger"
              :loading="deletingVersion === row.version"
              :disabled="!!deletingVersion"
              @click.stop="removeVersion(row)"
              >删除</el-button
            ></template
          ></el-table-column
        >
      </el-table>
      <el-table v-else :data="rows" row-key="id">
        <el-table-column label="时间" min-width="185"
          ><template #default="{ row }">{{
            date(row.created)
          }}</template></el-table-column
        >
        <el-table-column label="来源" width="100"
          ><template #default="{ row }">{{
            row.source === "har" ? "HAR" : "客户端"
          }}</template></el-table-column
        >
        <el-table-column label="应用版本" min-width="145"
          ><template #default="{ row }">{{
            row.clientVersion === "unknown" ? "未知版本" : row.clientVersion
          }}</template></el-table-column
        >
        <el-table-column label="平台" width="100"
          ><template #default="{ row }">{{
            row.summary.platform ?? "—"
          }}</template></el-table-column
        >
        <el-table-column label="登录状态" min-width="125"
          ><template #default="{ row }">{{
            row.summary.authStatus ?? "—"
          }}</template></el-table-column
        >
        <el-table-column label="编码" min-width="160" prop="encoding" />
        <el-table-column label="状态" width="120"
          ><template #default="{ row }">
            <el-button
              v-if="row.error"
              link
              type="danger"
              @click="showError(row.error)"
              >重发失败</el-button
            >
            <el-tag v-else :type="row.hasResponse ? 'success' : 'info'">{{
              row.hasResponse ? "已获取配置" : "已缓存"
            }}</el-tag>
          </template></el-table-column
        >
        <el-table-column label="操作" width="285" fixed="right"
          ><template #default="{ row }">
            <el-button
              link
              type="primary"
              :loading="openingDetail === `${row.id}/decoded`"
              :disabled="
                !!deletingRequest ||
                (!!openingDetail && openingDetail !== `${row.id}/decoded`)
              "
              @click="showDetail(row)"
              >解密内容</el-button
            >
            <el-button
              link
              type="primary"
              :loading="openingDetail === `${row.id}/headers`"
              :disabled="
                !!deletingRequest ||
                (!!openingDetail && openingDetail !== `${row.id}/headers`)
              "
              @click="showDetail(row, 'headers')"
              >详情</el-button
            ><el-button
              link
              type="primary"
              :loading="openingReplay === row.id"
              :disabled="
                !!deletingRequest ||
                (!!openingReplay && openingReplay !== row.id)
              "
              @click="openReplay(row)"
              >重发</el-button
            ><el-button
              link
              type="danger"
              :loading="deletingRequest === row.id"
              :disabled="!!deletingRequest && deletingRequest !== row.id"
              @click="removeRequest(row)"
              >删除</el-button
            >
          </template></el-table-column
        >
      </el-table>
    </el-card>
    <el-drawer
      v-model="drawer"
      title="请求详情"
      size="min(760px, 95vw)"
      class="json-drawer request-detail"
      destroy-on-close
    >
      <el-tabs v-if="detail" v-model="detailTab">
        <el-tab-pane label="解密内容" name="decoded">
          <JsonEditor
            :model-value="JSON.stringify(detail.decoded, null, 2)"
            readonly
            label="解密后的客户端请求"
            fill
          />
        </el-tab-pane>
        <el-tab-pane label="请求头" name="headers">
          <pre>{{ JSON.stringify(detail.headers, null, 2) }}</pre>
        </el-tab-pane>
        <el-tab-pane label="原始请求" name="raw">
          <pre>{{ originalBody() }}</pre>
        </el-tab-pane>
        <el-tab-pane v-if="detail.response" label="返回配置" name="response"
          ><JsonEditor
            :model-value="JSON.stringify(detail.response, null, 2)"
            readonly
            label="客户端返回配置"
            fill
        /></el-tab-pane>
        <el-tab-pane v-if="detail.replayResponse" label="重放配置" name="replay"
          ><JsonEditor
            :model-value="JSON.stringify(detail.replayResponse, null, 2)"
            readonly
            label="重放获取的配置"
            fill
        /></el-tab-pane>
        <el-tab-pane v-if="detail.error" label="失败详情" name="error">
          <pre>{{ detail.error }}</pre>
        </el-tab-pane>
      </el-tabs>
    </el-drawer>
    <el-dialog
      v-model="replayDialog"
      title="重发请求"
      width="min(520px, 95vw)"
      :close-on-click-modal="!replaying"
    >
      <el-form label-position="top">
        <el-form-item label="获取方式"
          ><el-radio-group v-model="replayMode"
            ><el-radio-button value="replace">替换配置</el-radio-button
            ><el-radio-button value="add"
              >新增版本配置</el-radio-button
            ></el-radio-group
          ></el-form-item
        >
        <template v-if="replayMode === 'add'"
          ><el-form-item label="版本"
            ><el-input v-model="newVersion" /></el-form-item
          ><el-form-item label="名称"
            ><el-input v-model="newName" /></el-form-item
          ><el-form-item label="状态"
            ><el-switch v-model="newEnabled" active-text="启用" /></el-form-item
        ></template>
        <el-form-item label="代理地址"
          ><el-input
            v-model="proxy"
            placeholder="http://127.0.0.1:7890"
            clearable
        /></el-form-item>
        <el-form-item label="上游 IP"
          ><el-input v-model="upstreamIp" clearable
        /></el-form-item>
      </el-form>
      <template #footer
        ><el-button type="primary" :loading="replaying" @click="replay"
          >重发</el-button
        ></template
      >
    </el-dialog>
    <el-dialog v-model="errorDialog" title="失败详情" width="min(780px, 95vw)">
      <pre class="error-details">{{ errorText }}</pre>
    </el-dialog>
    <el-dialog
      v-model="reviewDialog"
      :title="`配置差异 · ${review?.profileName ?? '默认配置'}`"
      width="min(1280px, 96vw)"
      destroy-on-close
      @close="discardReview"
    >
      <ReplayReviewPanel v-if="review" :review="review" @applied="applied" />
    </el-dialog>
  </div>
</template>

<style scoped>
.counts {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
  margin-bottom: 20px;
}
.counts span {
  color: var(--el-text-color-secondary);
  font-size: 14px;
}
.counts strong {
  display: block;
  margin-top: 12px;
  font-size: 30px;
  font-weight: 600;
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.version-heading {
  display: flex;
  align-items: center;
  gap: 12px;
}
.error-details {
  max-height: 65vh;
}
pre {
  overflow: auto;
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
@media (max-width: 600px) {
  .counts {
    gap: 8px;
  }
  .counts strong {
    font-size: 24px;
  }
}
</style>
