<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, type PresetGroup, type PresetSummary } from "@/api/cloud";

defineOptions({ name: "PresetRules" });
const summary = ref<PresetSummary>({ shared: [], versions: [] });
const loading = ref(false);
const removing = ref("");
function formatValue(value: any) {
  return typeof value === "string" ? value : JSON.stringify(value);
}
async function load() {
  loading.value = true;
  try {
    summary.value = await api<PresetSummary>("get", "presets");
  } finally {
    loading.value = false;
  }
}
async function remove(group: PresetGroup) {
  if (removing.value) return;
  removing.value = group.feature;
  try {
    await api(
      "delete",
      `presets?feature=${encodeURIComponent(group.feature)}`
    );
    await load();
  } finally {
    removing.value = "";
  }
}
onMounted(() => load().catch(() => {}));
</script>

<template>
  <el-card v-loading="loading" shadow="never">
    <template #header>
      <div class="toolbar">
        <span>预设规则</span>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
    </template>
    <el-empty
      v-if="!summary.shared.length && !summary.versions.length"
      description="没有预设条目"
    />
    <div v-if="summary.shared.length" class="group">
      <h3>跨版本共用</h3>
      <div
        v-for="group in summary.shared"
        :key="group.feature"
        class="feature"
      >
        <div class="feature-heading">
          <div>
            <code>{{ group.feature }}</code
            ><strong>{{ group.name || "—" }}</strong
            ><span class="value">{{ formatValue(group.value) }}</span>
          </div>
          <el-button
            v-if="group.overridden"
            link
            type="danger"
            :loading="removing === group.feature"
            @click="remove(group)"
            >移除</el-button
          >
        </div>
        <el-table :data="group.items" row-key="id">
          <el-table-column prop="version" label="版本" min-width="150" />
          <el-table-column prop="id" label="ID" min-width="200" />
          <el-table-column label="功能中文名" min-width="200"
            ><template #default="{ row }">{{
              row.name || "—"
            }}</template></el-table-column
          >
        </el-table>
      </div>
    </div>
    <div
      v-for="version in summary.versions"
      :key="version.version"
      class="group"
    >
      <h3>{{ version.version }} 专属</h3>
      <div
        v-for="group in version.features"
        :key="group.feature"
        class="feature"
      >
        <div class="feature-heading">
          <div>
            <code>{{ group.feature }}</code
            ><strong>{{ group.name || "—" }}</strong
            ><span class="value">{{ formatValue(group.value) }}</span>
          </div>
          <el-button
            v-if="group.overridden"
            link
            type="danger"
            :loading="removing === group.feature"
            @click="remove(group)"
            >移除</el-button
          >
        </div>
        <el-table :data="group.items" row-key="id">
          <el-table-column prop="id" label="ID" min-width="200" />
          <el-table-column label="功能中文名" min-width="200"
            ><template #default="{ row }">{{
              row.name || "—"
            }}</template></el-table-column
          >
        </el-table>
      </div>
    </div>
  </el-card>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.group {
  margin-bottom: 28px;
}
.feature-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 18px 0 10px;
}
.feature-heading > div {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.feature-heading code {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.feature-heading strong {
  font-size: 14px;
}
.feature-heading .value {
  padding: 2px 6px;
  border: 1px solid var(--el-border-color);
  border-radius: 4px;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  overflow-wrap: anywhere;
}
</style>
