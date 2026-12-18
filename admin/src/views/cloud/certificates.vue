<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, date } from "@/api/cloud";
defineOptions({ name: "Certificates" });
const certificate = ref<any>({});
onMounted(async () => {
  certificate.value = (await api("get", "status")).certificate;
});
</script>

<template>
  <el-card shadow="never" class="certificate-card">
    <template #header>本地 CA</template>
    <el-descriptions :column="1" border>
      <el-descriptions-item label="签发域名"
        >ab.chatgpt.com</el-descriptions-item
      ><el-descriptions-item label="域名证书有效期">{{
        date(certificate.expires)
      }}</el-descriptions-item
      ><el-descriptions-item label="CA 有效期">{{
        date(certificate.caExpires)
      }}</el-descriptions-item>
    </el-descriptions>
    <el-button
      type="primary"
      tag="a"
      href="/ca.crt"
      download="ab-local-ca.crt"
      class="download"
      >下载 CA 证书</el-button
    >
  </el-card>
</template>

<style scoped>
.certificate-card {
  max-width: 780px;
}
.download {
  margin-top: 24px;
}
</style>
