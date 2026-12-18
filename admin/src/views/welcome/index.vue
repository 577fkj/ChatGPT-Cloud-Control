<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { ElMessage } from "element-plus";
import { api, date, type ReplayReview } from "@/api/cloud";
import ReplayReviewPanel from "@/views/cloud/replay-review.vue";
import JsonEditor from "@/components/JsonEditor/index.vue";

defineOptions({ name: "Welcome" });
const rows = ref<any[]>([]);
const versions = ref<{ version: string; count: number }[]>([]);
const version = ref("");
const retention = ref(10);
const status = ref<any>({ counts: {} });
const loading = ref(false);
const fileInput = ref<HTMLInputElement>();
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
async function refresh() {
  loading.value = true;
  try {
    const result = await Promise.all([
      api("get", "requests", { version: version.value }),
      api("get", "status"),
      api("get", "request-versions"),
      api("get", "request-retention")
    ]);
    rows.value = result[0];
    status.value = result[1];
    versions.value = result[2].items;
    retention.value = result[3].perVersion;
  } finally {
    loading.value = false;
  }
}
async function saveRetention(value: number) {
  await api("put", "request-retention", { perVersion: value });
  await refresh();
}
async function importHar(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  try {
    if (file.size > 32 * 1024 * 1024) {
      ElMessage.error("HAR 超过 32 MiB");
      return;
    }
    await api("post", "har", await file.text());
    ElMessage.success("导入成功");
    await refresh();
  } finally {
    input.value = "";
  }
}
async function showDetail(row: any, tab = "decoded") {
  detail.value = await api("get", `requests/${row.id}`);
  detailTab.value = tab;
  drawer.value = true;
}
async function openReplay(row: any) {
  const network = await api("get", "settings");
  proxy.value = network.proxy;
  upstreamIp.value = network.upstreamIp;
  replayId.value = row.id;
  replayMode.value = "replace";
  newVersion.value = row.clientVersion === "unknown" ? "" : row.clientVersion;
  newName.value = `版本 ${newVersion.value}`;
  newEnabled.value = true;
  replayDialog.value = true;
}
async function replay() {
  replaying.value = true;
  try {
    const result = await api("post", `requests/${replayId.value}/replay`, {
      proxy: proxy.value,
      upstreamIp: upstreamIp.value,
      mode: replayMode.value,
      version: newVersion.value,
      name: newName.value,
      enabled: newEnabled.value
    });
    if (result.created) {
      ElMessage.success("已新增版本配置");
    } else {
      review.value = result.review;
      reviewDialog.value = true;
      ElMessage.success("已获取云端配置");
    }
    replayDialog.value = false;
    await refresh();
  } finally {
    replaying.value = false;
  }
}
async function openReview() {
  const result = await api<ReplayReview | null>("get", "replay-review");
  if (result) {
    review.value = result;
    reviewDialog.value = true;
  } else {
    ElMessage.info("没有待确认的云端配置");
    await refresh();
  }
}
async function applied() {
  reviewDialog.value = false;
  review.value = undefined;
  await refresh();
}
function originalBody() {
  return detail.value ? atob(detail.value.bodyBase64) : "";
}
onMounted(() => {
  refresh().catch(() => {});
  timer = setInterval(() => {
    if (!loading.value) refresh().catch(() => {});
  }, 5000);
});
onUnmounted(() => clearInterval(timer));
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
          <el-select
            v-model="version"
            clearable
            placeholder="全部版本"
            aria-label="客户端版本"
            style="width: 250px"
            @change="refresh"
            ><el-option
              v-for="item in versions"
              :key="item.version"
              :value="item.version"
              :label="`${item.version === 'unknown' ? '未知版本' : item.version} (${item.count})`"
          /></el-select>
          <div>
            <span>每个版本保留</span
            ><el-input-number
              v-model="retention"
              aria-label="每个版本保留"
              :min="1"
              :max="1000"
              style="width: 125px; margin: 0 12px"
              @change="saveRetention"
            />
            <el-button @click="refresh">刷新</el-button
            ><el-button
              v-if="status.pendingReplay"
              type="warning"
              @click="openReview"
              >查看待确认差异</el-button
            ><el-button type="primary" @click="fileInput?.click()"
              >导入 HAR</el-button
            >
            <input
              ref="fileInput"
              type="file"
              accept=".har,application/json"
              hidden
              @change="importHar"
            />
          </div>
        </div>
      </template>
      <el-table v-loading="loading" :data="rows" row-key="id">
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
            <el-tooltip v-if="row.error" :content="row.error"
              ><el-tag type="danger">重发失败</el-tag></el-tooltip
            >
            <el-tag
              v-else-if="status.pendingReplay?.requestId === row.id"
              type="warning"
              >待确认</el-tag
            >
            <el-tag v-else :type="row.hasResponse ? 'success' : 'info'">{{
              row.hasResponse ? "已获取配置" : "已缓存"
            }}</el-tag>
          </template></el-table-column
        >
        <el-table-column label="操作" width="225" fixed="right"
          ><template #default="{ row }">
            <el-button link type="primary" @click="showDetail(row)"
              >解密内容</el-button
            >
            <el-button link type="primary" @click="showDetail(row, 'headers')"
              >详情</el-button
            ><el-button link type="primary" @click="openReplay(row)"
              >重发</el-button
            >
          </template></el-table-column
        >
      </el-table>
    </el-card>
    <el-drawer v-model="drawer" title="请求详情" size="min(760px, 95vw)">
      <el-tabs v-if="detail" v-model="detailTab">
        <el-tab-pane label="解密内容" name="decoded">
          <JsonEditor
            :model-value="JSON.stringify(detail.decoded, null, 2)"
            readonly
            label="解密后的客户端请求"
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
        /></el-tab-pane>
        <el-tab-pane v-if="detail.replayResponse" label="重放配置" name="replay"
          ><JsonEditor
            :model-value="JSON.stringify(detail.replayResponse, null, 2)"
            readonly
            label="重放获取的配置"
        /></el-tab-pane>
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
    <el-dialog
      v-model="reviewDialog"
      :title="`配置差异 · ${review?.profileName ?? '默认配置'}`"
      width="min(1280px, 96vw)"
      destroy-on-close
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
