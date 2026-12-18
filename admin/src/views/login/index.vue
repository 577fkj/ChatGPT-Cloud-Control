<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { useUserStoreHook } from "@/store/modules/user";
import { useLayout } from "@/layout/hooks/useLayout";
import { initRouter, getTopMenu } from "@/router/utils";

defineOptions({ name: "Login" });
const router = useRouter();
const loading = ref(false);
const form = reactive({ username: "admin", password: "" });
useLayout().initStorage();
async function login() {
  if (!form.password || loading.value) return;
  loading.value = true;
  try {
    const response = await useUserStoreHook().loginByUsername(form);
    if (response.success) {
      await initRouter();
      await router.push(getTopMenu(true)?.path ?? "/welcome");
    }
  } catch (error: any) {
    ElMessage.error(error.response?.data?.detail ?? "登录失败");
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <main class="login-page">
    <el-card class="login-card" shadow="never">
      <h1>AB 配置管理</h1>
      <el-form label-position="top" @submit.prevent="login">
        <el-form-item label="账号"
          ><el-input v-model="form.username" autocomplete="username"
        /></el-form-item>
        <el-form-item label="密码"
          ><el-input
            v-model="form.password"
            type="password"
            show-password
            autocomplete="current-password"
        /></el-form-item>
        <el-button
          type="primary"
          native-type="submit"
          :loading="loading"
          :disabled="!form.password"
          >登录</el-button
        >
      </el-form>
    </el-card>
  </main>
</template>

<style scoped>
.login-page {
  display: grid;
  min-height: 100vh;
  place-items: center;
  background: #f4f6f8;
}
.login-card {
  width: min(380px, 90vw);
  padding: 16px;
  border-radius: 12px;
}
h1 {
  margin-bottom: 28px;
  font-size: 23px;
  font-weight: 600;
}
.el-button {
  width: 100%;
  margin-top: 8px;
}
</style>
