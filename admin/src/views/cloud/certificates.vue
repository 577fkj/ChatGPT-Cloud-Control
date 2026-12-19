<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, date, download } from "@/api/cloud";
import { ElMessage, ElMessageBox } from "element-plus";
defineOptions({ name: "Certificates" });
const certificate = ref<any>({});
const regenerating = ref(false);
const downloading = ref(false);
const loading = ref(false);
async function downloadCa() {
  if (downloading.value) return;
  downloading.value = true;
  try {
    await download("/ca.crt", "ab-local-ca.crt");
  } catch {
  } finally {
    downloading.value = false;
  }
}
async function regenerate() {
  try {
    await ElMessageBox.confirm(
      "重新生成后需要下载并安装新 CA，旧 CA 无法验证新证书。",
      "重新生成 CA",
      {
        type: "warning",
        confirmButtonText: "重新生成",
        cancelButtonText: "取消"
      }
    );
  } catch {
    return;
  }
  regenerating.value = true;
  try {
    certificate.value = (
      await api("post", "certificates/regenerate", { confirmed: true })
    ).certificate;
    ElMessage.success("CA 已重新生成");
  } finally {
    regenerating.value = false;
  }
}
onMounted(async () => {
  loading.value = true;
  try {
    certificate.value = (await api("get", "status")).certificate;
  } catch {
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <el-card shadow="never" class="certificate-card">
    <template #header>本地 CA</template>
    <el-descriptions v-loading="loading" :column="1" border>
      <el-descriptions-item label="签发域名"
        >ab.chatgpt.com</el-descriptions-item
      ><el-descriptions-item label="域名证书有效期">{{
        date(certificate.expires)
      }}</el-descriptions-item
      ><el-descriptions-item label="CA 有效期">{{
        date(certificate.caExpires)
      }}</el-descriptions-item>
    </el-descriptions>
    <div class="actions">
      <el-button
        type="primary"
        :loading="downloading"
        :disabled="regenerating"
        @click="downloadCa"
        >下载 CA 证书</el-button
      ><el-button :loading="regenerating" @click="regenerate"
        >重新生成 CA</el-button
      >
    </div>
  </el-card>
</template>

<style scoped>
.certificate-card {
  max-width: 780px;
}
.actions {
  margin-top: 24px;
}
</style>
