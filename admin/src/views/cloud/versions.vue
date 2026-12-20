<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { api, download } from "@/api/cloud";
import JsonEditor from "@/components/JsonEditor/index.vue";
import CloudRules from "./rules.vue";

defineOptions({ name: "VersionConfigs" });
type Profile = {
  id: string;
  name: string;
  enabled: boolean;
  version: string;
  minVersion: string;
  maxVersion: string;
  preset: boolean;
  revision: number;
  config?: any;
};
const rows = ref<Profile[]>([]);
const clients = ref<
  { version: string; profileName: string; matchType: string }[]
>([]);
const route = useRoute();
const router = useRouter();
const active = computed(() =>
  rows.value.find(row => row.id === route.query.profile)
);
const matches: Record<string, string> = {
  exact: "指定版本",
  base: "主版本",
  range: "版本范围",
  nearest: "最近版本",
  default: "默认配置"
};
async function showRules(row?: Profile) {
  await router.push({
    path: "/versions",
    query: row ? { profile: row.id } : {}
  });
  if (!row) await load();
}
const loading = ref(false);
const saving = ref(false);
const dialog = ref(false);
const mode = ref("exact");
const editingId = ref("");
const revision = ref(0);
const jsonText = ref("");
const jsonError = ref("");
const importDialog = ref(false);
const importText = ref("");
const importMode = ref("add");
const importError = ref("");
const importing = ref(false);
const importFile = ref<HTMLInputElement>();
const readingImport = ref(false);
const opening = ref("");
const exporting = ref("");
const removing = ref("");
const toggling = ref("");
async function readImport(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (file.size > 128 * 1024 * 1024) {
    ElMessage.error("JSON 文件不能超过 128 MiB");
    return;
  }
  try {
    readingImport.value = true;
    const text = await file.text();
    JSON.parse(text);
    importText.value = text;
    importMode.value = "add";
    importError.value = "";
    importDialog.value = true;
  } catch (error) {
    ElMessage.error((error as Error).message);
  } finally {
    readingImport.value = false;
  }
}
async function importConfigs() {
  if (importing.value) return;
  try {
    JSON.parse(importText.value);
  } catch (error) {
    importError.value = (error as Error).message;
    return;
  }
  importing.value = true;
  try {
    const result = await api("post", "version-configs/import", {
      document: importText.value,
      mode: importMode.value
    });
    importDialog.value = false;
    ElMessage.success(`已导入 ${result.imported} 份版本配置`);
    await load();
  } finally {
    importing.value = false;
  }
}
async function exportConfigs(row?: Profile) {
  if (exporting.value) return;
  exporting.value = row?.id ?? "all";
  try {
    await download(
      "version-configs/export",
      row
        ? `version-${row.version || `${row.minVersion || "min"}-${row.maxVersion || "max"}`}.json`
        : "version-configs.json",
      row ? { profileId: row.id } : undefined
    );
  } catch {
  } finally {
    exporting.value = "";
  }
}
const form = reactive({
  name: "",
  enabled: true,
  version: "",
  minVersion: "",
  maxVersion: "",
  preset: false
});
let loadSequence = 0;
async function load() {
  const sequence = ++loadSequence;
  loading.value = true;
  try {
    const result = await api<{
      items: Profile[];
      clients: typeof clients.value;
    }>("get", "version-configs");
    if (sequence !== loadSequence) return;
    rows.value = result.items;
    clients.value = result.clients;
  } finally {
    if (sequence === loadSequence) loading.value = false;
  }
}
async function open(row?: Profile) {
  if (opening.value) return;
  opening.value = row?.id ?? "new";
  try {
    jsonError.value = "";
    editingId.value = row?.id ?? "";
    const profile = row
      ? await api<Profile>("get", `version-configs/${row.id}`)
      : undefined;
    Object.assign(form, {
      name: profile?.name ?? "",
      enabled: profile?.enabled ?? true,
      version: profile?.version ?? "",
      minVersion: profile?.minVersion ?? "",
      maxVersion: profile?.maxVersion ?? "",
      preset: profile?.preset ?? false
    });
    revision.value = profile?.revision ?? 0;
    mode.value = profile?.minVersion || profile?.maxVersion ? "range" : "exact";
    jsonText.value = JSON.stringify(
      profile?.config ?? (await api("get", "config")),
      null,
      2
    );
    dialog.value = true;
  } catch {
  } finally {
    opening.value = "";
  }
}
async function save() {
  if (saving.value) return;
  let config: any;
  try {
    config = JSON.parse(jsonText.value);
  } catch (error) {
    jsonError.value = (error as Error).message;
    return;
  }
  saving.value = true;
  try {
    const value = {
      ...form,
      version: mode.value === "exact" ? form.version : "",
      minVersion: mode.value === "range" ? form.minVersion : "",
      maxVersion: mode.value === "range" ? form.maxVersion : "",
      config,
      revision: revision.value
    };
    await api(
      editingId.value ? "put" : "post",
      editingId.value
        ? `version-configs/${editingId.value}`
        : "version-configs",
      value
    );
    dialog.value = false;
    ElMessage.success("已保存");
    await load();
  } finally {
    saving.value = false;
  }
}
async function togglePreset(row: Profile, value: boolean) {
  if (toggling.value) return;
  toggling.value = row.id;
  try {
    const result = await api<{ preset: boolean; revision: number }>(
      "put",
      `version-configs/${row.id}/preset`,
      { enabled: value, revision: row.revision }
    );
    row.preset = result.preset;
    row.revision = result.revision;
  } catch {
    await load();
  } finally {
    toggling.value = "";
  }
}
async function remove(row: Profile) {
  if (removing.value) return;
  removing.value = row.id;
  try {
    await api("delete", `version-configs/${row.id}`, {
      revision: row.revision
    });
    await load();
  } catch {
  } finally {
    removing.value = "";
  }
}
onMounted(load);
</script>

<template>
  <CloudRules
    v-if="active"
    :profile-id="active.id"
    :profile-name="active.name"
    @back="showRules()"
  />
  <el-card v-else shadow="never">
    <template #header
      ><div class="toolbar">
        <span>版本配置</span>
        <div>
          <el-button :loading="readingImport" @click="importFile?.click()"
            >导入 JSON</el-button
          >
          <el-button
            :loading="exporting === 'all'"
            :disabled="!!exporting && exporting !== 'all'"
            @click="exportConfigs()"
            >导出全部 JSON</el-button
          >
          <el-button :loading="loading" @click="load">刷新</el-button
          ><el-button
            type="primary"
            :loading="opening === 'new'"
            :disabled="!!opening && opening !== 'new'"
            @click="open()"
            >新增</el-button
          >
        </div>
      </div></template
    >
    <el-table v-loading="loading" :data="rows" row-key="id">
      <el-table-column prop="name" label="名称" min-width="180" />
      <el-table-column label="版本" min-width="240"
        ><template #default="{ row }">{{
          row.version ||
          `${row.minVersion || "不限"} 至 ${row.maxVersion || "不限"}`
        }}</template></el-table-column
      >
      <el-table-column label="状态" width="100"
        ><template #default="{ row }"
          ><el-tag :type="row.enabled ? 'success' : 'info'">{{
            row.enabled ? "启用" : "停用"
          }}</el-tag></template
        ></el-table-column
      >
      <el-table-column label="预设覆盖" width="110"
        ><template #default="{ row }"
          ><el-switch
            :model-value="row.preset"
            :loading="toggling === row.id"
            :disabled="!!toggling && toggling !== row.id"
            @change="
              value => togglePreset(row as Profile, value as boolean)
            " /></template
      ></el-table-column>
      <el-table-column label="操作" width="320"
        ><template #default="{ row }"
          ><el-button link type="primary" @click="showRules(row as Profile)"
            >云控规则</el-button
          >
          <el-button
            link
            type="primary"
            :loading="opening === row.id"
            :disabled="!!opening && opening !== row.id"
            @click="open(row as Profile)"
            >编辑</el-button
          ><el-button
            link
            type="primary"
            :loading="exporting === row.id"
            :disabled="!!exporting && exporting !== row.id"
            @click="exportConfigs(row as Profile)"
            >导出 JSON</el-button
          ><el-button
            link
            type="danger"
            :loading="removing === row.id"
            :disabled="!!removing && removing !== row.id"
            @click="remove(row as Profile)"
            >删除</el-button
          ></template
        ></el-table-column
      >
    </el-table>
    <el-table v-if="clients.length" :data="clients" class="clients"
      ><el-table-column label="客户端版本"
        ><template #default="{ row }">{{
          row.version || "未知版本"
        }}</template></el-table-column
      ><el-table-column prop="profileName" label="匹配配置" />
      <el-table-column label="匹配方式"
        ><template #default="{ row }">{{
          matches[row.matchType]
        }}</template></el-table-column
      >
    </el-table>
  </el-card>
  <input
    ref="importFile"
    type="file"
    accept=".json,application/json"
    hidden
    @change="readImport"
  />
  <el-dialog
    v-model="dialog"
    :title="editingId ? '编辑版本配置' : '新增版本配置'"
    width="min(1100px, 96vw)"
    class="json-dialog"
    top="4vh"
    destroy-on-close
  >
    <el-form label-position="top" class="version-form">
      <div class="fields">
        <el-form-item label="名称"
          ><el-input v-model="form.name" /></el-form-item
        ><el-form-item label="状态"
          ><el-switch v-model="form.enabled" active-text="启用"
        /></el-form-item>
      </div>
      <el-form-item label="匹配方式"
        ><el-radio-group v-model="mode"
          ><el-radio-button value="exact">指定版本</el-radio-button
          ><el-radio-button value="range"
            >版本范围</el-radio-button
          ></el-radio-group
        ></el-form-item
      >
      <el-form-item label="预设覆盖"
        ><el-switch v-model="form.preset"
      /></el-form-item>
      <el-form-item v-if="mode === 'exact'" label="版本"
        ><el-input v-model="form.version" placeholder="26.1212.5555"
      /></el-form-item>
      <div v-else class="fields">
        <el-form-item label="最低版本"
          ><el-input v-model="form.minVersion" clearable /></el-form-item
        ><el-form-item label="最高版本"
          ><el-input v-model="form.maxVersion" clearable
        /></el-form-item>
      </div>
      <el-form-item label="配置 JSON" class="config-field"
        ><JsonEditor v-model="jsonText" label="版本配置 JSON" fill
      /></el-form-item>
      <el-alert
        v-if="jsonError"
        :title="jsonError"
        type="error"
        :closable="false"
      />
    </el-form>
    <template #footer
      ><el-button type="primary" :loading="saving" @click="save"
        >保存</el-button
      ></template
    >
  </el-dialog>
  <el-dialog
    v-model="importDialog"
    title="导入版本配置"
    width="min(1100px, 96vw)"
    top="4vh"
    class="json-dialog"
    destroy-on-close
    :close-on-click-modal="!importing"
  >
    <div class="import-content">
      <el-radio-group v-model="importMode">
        <el-radio-button value="add">新增</el-radio-button>
        <el-radio-button value="replace">替换相同版本</el-radio-button>
      </el-radio-group>
      <JsonEditor v-model="importText" label="导入版本配置 JSON" fill />
      <el-alert
        v-if="importError"
        :title="importError"
        type="error"
        :closable="false"
      />
    </div>
    <template #footer
      ><el-button type="primary" :loading="importing" @click="importConfigs"
        >导入</el-button
      ></template
    >
  </el-dialog>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.fields {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.clients {
  margin-top: 24px;
}
.version-form,
.import-content {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}
.import-content {
  gap: 16px;
}
.version-form .config-field {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}
.config-field :deep(.el-form-item__content) {
  flex: 1;
  min-height: 0;
}
@media (max-width: 600px) {
  .fields {
    grid-template-columns: 1fr;
  }
}
</style>
