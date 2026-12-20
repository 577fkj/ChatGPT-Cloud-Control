<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  api,
  download,
  type PresetGroup,
  type PresetSummary
} from "@/api/cloud";

defineOptions({ name: "PresetRules" });
const summary = ref<PresetSummary>({
  cloud: [],
  local: []
});
const source = ref<"cloud" | "local">("cloud");
const loading = ref(false);
const changing = ref("");
const exporting = ref(false);
const importing = ref(false);
const importFile = ref<HTMLInputElement>();
const importMode = ref("add");
const groups = computed(() => summary.value[source.value]);

async function load() {
  loading.value = true;
  try {
    summary.value = await api<PresetSummary>("get", "presets");
  } finally {
    loading.value = false;
  }
}

async function toggleGroup(group: PresetGroup, enabled: boolean) {
  const key = `${group.source}/${group.id}`;
  if (changing.value) return;
  changing.value = key;
  try {
    await api("put", `preset-groups/${group.source}/${group.id}`, { enabled });
    group.enabled = enabled;
  } finally {
    changing.value = "";
  }
}

async function toggleItem(
  group: PresetGroup,
  feature: string,
  enabled: boolean
) {
  const key = `${group.source}/${group.id}/${feature}`;
  if (changing.value) return;
  changing.value = key;
  try {
    await api(
      "put",
      `preset-groups/${group.source}/${group.id}/items/${encodeURIComponent(feature)}`,
      { enabled }
    );
    group.items.find(item => item.feature === feature)!.enabled = enabled;
  } finally {
    changing.value = "";
  }
}

async function remove(group: PresetGroup) {
  try {
    await ElMessageBox.confirm(`删除“${group.name}”？`, "删除预设分组", {
      type: "warning"
    });
    await api("delete", `preset-groups/local/${group.id}`);
    await load();
  } catch {}
}

async function exportPresets(group?: PresetGroup) {
  if (exporting.value) return;
  exporting.value = true;
  try {
    await download(
      `presets/export?source=${source.value}${group ? `&group_id=${encodeURIComponent(group.id)}` : ""}`,
      group ? `preset-${group.id}.json` : `presets-${source.value}.json`
    );
  } finally {
    exporting.value = false;
  }
}

async function readImport(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (file.size > 32 * 1024 * 1024) {
    ElMessage.error("JSON 文件不能超过 32 MiB");
    return;
  }
  importing.value = true;
  try {
    const document = await file.text();
    try {
      JSON.parse(document);
    } catch (error) {
      ElMessage.error((error as Error).message);
      return;
    }
    const result = await api<{ imported: number }>("post", "presets/import", {
      document,
      mode: importMode.value
    });
    ElMessage.success(`已导入 ${result.imported} 个分组`);
    source.value = "local";
    await load();
  } catch {
  } finally {
    importing.value = false;
  }
}

onMounted(() => load().catch(() => {}));
</script>

<template>
  <el-card shadow="never">
    <template #header>
      <div class="toolbar">
        <div class="tabs">
          <span>预设规则</span>
          <el-radio-group v-model="source" size="small">
            <el-radio-button value="cloud">云端规则</el-radio-button>
            <el-radio-button value="local">本地规则</el-radio-button>
          </el-radio-group>
        </div>
        <div class="actions">
          <template v-if="source === 'local'">
            <el-select
              v-model="importMode"
              aria-label="导入方式"
              style="width: 150px"
            >
              <el-option label="追加导入" value="add" />
              <el-option label="替换本地规则" value="replace" />
            </el-select>
            <el-button :loading="importing" @click="importFile?.click()"
              >导入 JSON</el-button
            >
          </template>
          <el-button
            :loading="exporting"
            :disabled="!groups.length"
            @click="exportPresets()"
            >导出 JSON</el-button
          >
          <el-button :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>
    </template>
    <el-table v-loading="loading" :data="groups" row-key="id">
      <el-table-column type="expand">
        <template #default="{ row }">
          <el-table :data="row.items" row-key="feature" class="items">
            <el-table-column type="expand">
              <template #default="{ row: item }">
                <el-table
                  :data="item.versions"
                  row-key="version"
                  class="versions"
                >
                  <el-table-column
                    prop="version"
                    label="版本"
                    min-width="150"
                  />
                  <el-table-column label="类型" min-width="170">
                    <template #default="{ row: detail }">
                      {{ detail.hasRule ? detail.section : "—" }}
                    </template>
                  </el-table-column>
                  <el-table-column label="ID" min-width="170">
                    <template #default="{ row: detail }">
                      {{ detail.hasRule ? detail.id : "—" }}
                    </template>
                  </el-table-column>
                  <el-table-column label="默认值" min-width="160">
                    <template #default="{ row: detail }">
                      <template v-if="detail.hasDefault">
                        <el-tag
                          v-if="typeof detail.defaultValue === 'boolean'"
                          :type="detail.defaultValue ? 'success' : 'info'"
                          >{{ detail.defaultValue ? "true" : "false" }}</el-tag
                        >
                        <code v-else>{{
                          JSON.stringify(detail.defaultValue)
                        }}</code>
                      </template>
                      <span v-else>—</span>
                    </template>
                  </el-table-column>
                </el-table>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="功能" min-width="220" />
            <el-table-column prop="feature" label="feature" min-width="250" />
            <el-table-column label="配置值" min-width="160">
              <template #default="{ row: item }">
                <el-tag
                  v-if="typeof item.value === 'boolean'"
                  :type="item.value ? 'success' : 'info'"
                >
                  {{ item.value ? "true" : "false" }}
                </el-tag>
                <code v-else>{{ JSON.stringify(item.value) }}</code>
              </template>
            </el-table-column>
            <el-table-column label="启用" width="100">
              <template #default="{ row: item }">
                <el-switch
                  :model-value="item.enabled"
                  :loading="
                    changing === `${row.source}/${row.id}/${item.feature}`
                  "
                  :disabled="!!changing"
                  :aria-label="`${row.name} ${item.name}启用`"
                  @change="
                    value =>
                      toggleItem(
                        row as PresetGroup,
                        item.feature,
                        value as boolean
                      )
                  "
                />
              </template>
            </el-table-column>
          </el-table>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="分组" min-width="220" />
      <el-table-column prop="id" label="ID" min-width="210" />
      <el-table-column label="功能数" width="100">
        <template #default="{ row }">{{ row.items.length }}</template>
      </el-table-column>
      <el-table-column label="启用" width="100">
        <template #default="{ row }">
          <el-switch
            :model-value="row.enabled"
            :loading="changing === `${row.source}/${row.id}`"
            :disabled="!!changing"
            :aria-label="`${row.name}启用`"
            @change="value => toggleGroup(row as PresetGroup, value as boolean)"
          />
        </template>
      </el-table-column>
      <el-table-column label="操作" width="130" fixed="right">
        <template #default="{ row }">
          <el-button
            link
            type="primary"
            :loading="exporting"
            @click="exportPresets(row as PresetGroup)"
            >导出</el-button
          >
          <el-button
            v-if="source === 'local'"
            link
            type="danger"
            @click="remove(row as PresetGroup)"
            >删除</el-button
          >
        </template>
      </el-table-column>
      <template #empty><el-empty description="没有预设分组" /></template>
    </el-table>
  </el-card>
  <input
    ref="importFile"
    type="file"
    accept=".json,application/json"
    hidden
    @change="readImport"
  />
</template>

<style scoped>
.toolbar,
.tabs,
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}

.toolbar {
  justify-content: space-between;
}

.items {
  margin: 12px 0;
}

.versions {
  margin: 8px 0 8px 36px;
}

.actions .el-button + .el-button {
  margin-left: 0;
}
</style>
