<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import {
  api,
  download,
  type Rule,
  type Parameter,
  type JsonRule,
  type PresetSummary
} from "@/api/cloud";
import JsonEditor from "@/components/JsonEditor/index.vue";

defineOptions({ name: "CloudRules" });
const props = defineProps<{ profileId: string; profileName: string }>();
const emit = defineEmits<{ back: [] }>();
const pageSizes = [10, 25, 50, 100, 200];
const storedPageSize = Number(localStorage.getItem("rules-page-size"));
const filter = reactive({
  section: "",
  q: "",
  overridden: false,
  parsed: false,
  page: 1,
  limit: pageSizes.includes(storedPageSize) ? storedPageSize : 25
});
const revision = ref(0);
const rows = ref<Rule[]>([]);
const total = ref(0);
const loading = ref(false);
const drawer = ref(false);
const selected = ref<Rule>();
const drafts = ref<Record<string, any>>({});
const saving = ref(false);
const jsonDrawer = ref(false);
const jsonData = ref<JsonRule>();
const jsonText = ref("");
const jsonError = ref("");
const loadingJson = ref(false);
const exporting = ref("");
const savingPreset = ref("");
const table = ref();
const selectedRules = ref(new Map<string, Rule>());
const presetGroups = ref<PresetSummary>({
  cloud: [],
  local: []
});
const groupDialog = ref(false);
const groupMode = ref("new");
const groupName = ref("");
const groupId = ref("");
const confidence: Record<string, string> = {
  confirmed: "已确认",
  parameters: "参数解析",
  source: "源码解析",
  unresolved: "待解析"
};
const sectionNames: Record<string, string> = {
  feature_gates: "功能开关",
  dynamic_configs: "动态配置",
  layer_configs: "层配置"
};
async function load() {
  loading.value = true;
  try {
    const result = await api<{
      items: Rule[];
      total: number;
      revision: number;
    }>("get", "rules", { ...filter, profileId: props.profileId });
    rows.value = result.items;
    total.value = result.total;
    revision.value = result.revision;
  } finally {
    loading.value = false;
  }
}
function search() {
  filter.page = 1;
  load();
}
function changePageSize() {
  localStorage.setItem("rules-page-size", String(filter.limit));
  search();
}
function open(row: Rule) {
  selected.value = row;
  drafts.value = Object.fromEntries(
    row.parameters.map(p => [
      JSON.stringify(p.path),
      ["array", "object", "null"].includes(p.type)
        ? JSON.stringify(p.value, null, 2)
        : p.value
    ])
  );
  drawer.value = true;
}
async function save(row: Rule, parameter: Parameter, value: any) {
  if (saving.value) return;
  saving.value = true;
  try {
    await api("put", "overrides", {
      profileId: props.profileId,
      revision: revision.value,
      section: row.section,
      id: row.id,
      path: parameter.path,
      value
    });
    ElMessage.success("已保存");
    await load();
    if (
      selected.value?.id === row.id &&
      selected.value.section === row.section
    ) {
      const updated = rows.value.find(
        r => r.id === row.id && r.section === row.section
      );
      if (updated) open(updated);
    }
  } finally {
    saving.value = false;
  }
}
async function saveDraft(parameter: Parameter) {
  let value = drafts.value[JSON.stringify(parameter.path)];
  if (["array", "object", "null"].includes(parameter.type)) {
    try {
      value = JSON.parse(value);
    } catch {
      ElMessage.error("JSON 格式无效");
      return;
    }
  }
  if (selected.value) await save(selected.value, parameter, value);
}
async function reset(row: Rule, parameter: Parameter) {
  if (saving.value) return;
  saving.value = true;
  try {
    await api("delete", "overrides", {
      profileId: props.profileId,
      revision: revision.value,
      section: row.section,
      id: row.id,
      path: parameter.path
    });
    ElMessage.success("已恢复云端值");
    await load();
    const updated = rows.value.find(
      r => r.id === row.id && r.section === row.section
    );
    if (updated && drawer.value) open(updated);
  } catch {
  } finally {
    saving.value = false;
  }
}
function ruleKey(row: Rule) {
  return `${row.section}/${row.id}`;
}
function selectionChanged(selection: Rule[]) {
  const visible = new Set(rows.value.map(ruleKey));
  for (const key of visible) selectedRules.value.delete(key);
  for (const row of selection) selectedRules.value.set(ruleKey(row), row);
}
async function openGroupDialog() {
  if (!selectedRules.value.size) return;
  presetGroups.value = await api<PresetSummary>("get", "presets");
  groupId.value = presetGroups.value.local[0]?.id ?? "";
  groupMode.value = presetGroups.value.local.length ? "existing" : "new";
  groupName.value = "";
  groupDialog.value = true;
}
async function saveGroup() {
  const items = [...selectedRules.value.values()].map(row => ({
    feature: row.feature || `rule:${row.section}:${row.id}`,
    value: row.value
  }));
  if (!items.length) return;
  savingPreset.value = "group";
  try {
    if (groupMode.value === "new") {
      await api("post", "preset-groups", { name: groupName.value, items });
    } else {
      await api("put", `preset-groups/local/${groupId.value}/items`, { items });
    }
    groupDialog.value = false;
    selectedRules.value.clear();
    table.value?.clearSelection();
    ElMessage.success("已保存分组");
  } finally {
    savingPreset.value = "";
  }
}
function setJson(result: JsonRule) {
  jsonData.value = result;
  jsonText.value = JSON.stringify(result.document, null, 2);
  jsonError.value = "";
}
async function openJson() {
  if (loadingJson.value) return;
  loadingJson.value = true;
  try {
    setJson(
      await api<JsonRule>("get", "config/json", { profileId: props.profileId })
    );
    jsonDrawer.value = true;
  } catch {
  } finally {
    loadingJson.value = false;
  }
}
async function exportJson(type: string) {
  if (exporting.value) return;
  exporting.value = type;
  try {
    await download(
      type === "rules" ? "rules/export" : "config",
      type === "rules" ? "rules.json" : "initialize.json",
      { profileId: props.profileId }
    );
  } catch {
  } finally {
    exporting.value = "";
  }
}
async function reloadJson() {
  await openJson();
}
async function saveJson() {
  if (saving.value || loadingJson.value) return;
  if (!jsonData.value) return;
  let document: any;
  try {
    document = JSON.parse(jsonText.value);
  } catch (error) {
    jsonError.value = `JSON 格式无效：${(error as Error).message}`;
    return;
  }
  saving.value = true;
  try {
    setJson(
      await api<JsonRule>("put", "config/json", {
        profileId: props.profileId,
        document,
        revision: jsonData.value.revision
      })
    );
    ElMessage.success("JSON 已保存");
    await load();
  } finally {
    saving.value = false;
  }
}
onMounted(() => load().catch(() => {}));
watch(
  () => props.profileId,
  () => {
    drawer.value = jsonDrawer.value = false;
    selectedRules.value.clear();
    table.value?.clearSelection();
    search();
  }
);
</script>

<template>
  <el-card shadow="never">
    <template #header
      ><div class="rule-header">
        <el-button @click="emit('back')">返回版本配置</el-button
        ><span>{{ profileName }} · 云控规则</span>
      </div></template
    >
    <div class="filters">
      <el-select
        v-model="filter.section"
        aria-label="规则类型"
        style="width: 150px"
        @change="search"
      >
        <el-option label="全部规则" value="" /><el-option
          v-for="(label, key) in sectionNames"
          :key="key"
          :label="label"
          :value="key"
        />
      </el-select>
      <el-input
        v-model="filter.q"
        placeholder="搜索 ID、功能或参数"
        clearable
        class="search"
        @keyup.enter="search"
        @clear="search"
      />
      <el-button :loading="loading" @click="search">搜索</el-button
      ><el-checkbox v-model="filter.overridden" @change="search"
        >已修改</el-checkbox
      ><el-checkbox v-model="filter.parsed" @change="search"
        >已解析</el-checkbox
      >
      <div class="spacer" />
      <el-button
        :disabled="!selectedRules.size || !!savingPreset"
        @click="openGroupDialog"
      >
        分组{{ selectedRules.size ? ` (${selectedRules.size})` : "" }}
      </el-button>
      <el-button
        :loading="exporting === 'rules'"
        :disabled="!!exporting && exporting !== 'rules'"
        @click="exportJson('rules')"
        >导出规则 JSON</el-button
      ><el-button :loading="loadingJson" @click="openJson">编辑 JSON</el-button>
      <el-button
        :loading="exporting === 'config'"
        :disabled="!!exporting && exporting !== 'config'"
        @click="exportJson('config')"
        >导出配置</el-button
      >
    </div>
    <el-table
      ref="table"
      v-loading="loading"
      :data="rows"
      :row-key="row => row.section + '/' + row.id"
      @selection-change="selectionChanged"
    >
      <el-table-column type="selection" width="48" reserve-selection />
      <el-table-column prop="id" label="ID" width="135" />
      <el-table-column label="功能" min-width="250"
        ><template #default="{ row }"
          ><span>{{ row.featureName || row.name || row.title || "—" }}</span
          ><code v-if="row.feature" class="feature">{{ row.feature }}</code
          ><el-tag v-if="row.overridden" size="small" class="changed"
            >已修改</el-tag
          ></template
        ></el-table-column
      >
      <el-table-column label="类型" width="115"
        ><template #default="{ row }">{{
          sectionNames[row.section]
        }}</template></el-table-column
      >
      <el-table-column label="解析状态" width="105"
        ><template #default="{ row }"
          ><el-tag
            :type="row.confidence === 'confirmed' ? 'success' : 'info'"
            >{{ confidence[row.confidence] ?? row.confidence }}</el-tag
          ></template
        ></el-table-column
      >
      <el-table-column label="配置" min-width="210"
        ><template #default="{ row }">
          <el-switch
            v-if="row.section === 'feature_gates'"
            :model-value="row.value"
            :disabled="saving"
            :aria-label="row.name || row.id"
            @change="value => save(row as Rule, row.parameters[0], value)"
          />
          <span v-else class="parameter-preview">{{
            row.parameters
              .slice(0, 3)
              .map(p => p.label)
              .join(", ")
          }}</span>
        </template></el-table-column
      >
      <el-table-column label="操作" width="135" fixed="right"
        ><template #default="{ row }"
          ><el-button link type="primary" @click="open(row as Rule)"
            >配置</el-button
          ><el-button
            v-if="row.section === 'feature_gates' && row.overridden"
            link
            @click="reset(row as Rule, row.parameters[0])"
            >恢复</el-button
          ></template
        ></el-table-column
      >
    </el-table>
    <el-pagination
      v-model:current-page="filter.page"
      v-model:page-size="filter.limit"
      :total="total"
      :page-sizes="pageSizes"
      layout="total, sizes, prev, pager, next"
      class="pagination"
      @current-change="load"
      @size-change="changePageSize"
    />
  </el-card>
  <el-drawer
    v-model="drawer"
    :title="selected?.name || selected?.title || selected?.id"
    size="min(780px, 95vw)"
  >
    <template v-if="selected">
      <div class="rule-meta">
        <el-tag>{{ sectionNames[selected.section] }}</el-tag><code>{{
          selected.id
        }}</code
        ><span>版本 {{ selected.version }}</span>
      </div>
      <p v-if="selected.description" class="description">
        {{ selected.description }}
      </p>
      <el-form label-position="top" :disabled="saving">
        <el-form-item
          v-for="parameter in selected.parameters"
          :key="JSON.stringify(parameter.path)"
          :label="parameter.label"
        >
          <div class="parameter-editor">
            <el-switch
              v-if="parameter.type === 'boolean'"
              v-model="drafts[JSON.stringify(parameter.path)]"
              :aria-label="parameter.label"
              @change="saveDraft(parameter)"
            />
            <el-input-number
              v-else-if="parameter.type === 'number'"
              v-model="drafts[JSON.stringify(parameter.path)]"
              :aria-label="parameter.label"
              controls-position="right"
            />
            <el-input
              v-else-if="parameter.type === 'string'"
              v-model="drafts[JSON.stringify(parameter.path)]"
              :aria-label="parameter.label"
            />
            <el-input
              v-else
              v-model="drafts[JSON.stringify(parameter.path)]"
              type="textarea"
              :autosize="{ minRows: 3, maxRows: 10 }"
              :aria-label="parameter.label"
            />
            <el-button
              v-if="parameter.type !== 'boolean'"
              type="primary"
              :loading="saving"
              @click="saveDraft(parameter)"
              >保存</el-button
            ><el-button
              v-if="parameter.overridden"
              :loading="saving"
              @click="reset(selected, parameter)"
              >恢复</el-button
            >
          </div>
        </el-form-item>
      </el-form>
      <el-collapse v-if="selected.source?.length"
        ><el-collapse-item title="客户端引用位置"
          ><div
            v-for="source in selected.source"
            :key="source.file + source.offset"
            class="source"
          >
            <code>{{ source.file }} : {{ source.offset }}</code>
            <p>{{ source.summary }}</p>
          </div></el-collapse-item
        ></el-collapse
      >
    </template>
  </el-drawer>
  <el-dialog
    v-model="groupDialog"
    title="预设分组"
    width="min(520px, 94vw)"
    destroy-on-close
  >
    <el-form label-position="top" :disabled="savingPreset === 'group'">
      <el-form-item label="分组方式">
        <el-radio-group v-model="groupMode">
          <el-radio-button value="new">新建分组</el-radio-button>
          <el-radio-button
            value="existing"
            :disabled="!presetGroups.local.length"
            >加入已有分组</el-radio-button
          >
        </el-radio-group>
      </el-form-item>
      <el-form-item v-if="groupMode === 'new'" label="名称">
        <el-input v-model="groupName" aria-label="分组名称" maxlength="120" />
      </el-form-item>
      <el-form-item v-else label="分组">
        <el-select v-model="groupId" aria-label="已有分组" class="group-select">
          <el-option
            v-for="group in presetGroups.local"
            :key="group.id"
            :label="group.name"
            :value="group.id"
          />
        </el-select>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button
        :disabled="savingPreset === 'group'"
        @click="groupDialog = false"
        >取消</el-button
      >
      <el-button
        type="primary"
        :loading="savingPreset === 'group'"
        :disabled="groupMode === 'new' ? !groupName.trim() : !groupId"
        @click="saveGroup"
        >保存</el-button
      >
    </template>
  </el-dialog>
  <el-drawer
    v-model="jsonDrawer"
    class="json-drawer"
    :title="`编辑 JSON · ${profileName}`"
    size="min(920px, 96vw)"
    destroy-on-close
  >
    <template v-if="jsonData">
      <JsonEditor
        v-model="jsonText"
        :descriptions="jsonData.descriptions"
        :readonly="saving || loadingJson"
        label="云控配置 JSON 编辑器"
        fill
      />
      <el-alert
        v-if="jsonError"
        :title="jsonError"
        type="error"
        :closable="false"
        class="json-error"
      />
    </template>
    <template #footer
      ><el-button :loading="loadingJson" :disabled="saving" @click="reloadJson"
        >重新载入</el-button
      ><el-button type="primary" :loading="saving" @click="saveJson"
        >保存 JSON</el-button
      ></template
    >
  </el-drawer>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  margin-bottom: 20px;
}
.rule-header {
  display: flex;
  align-items: center;
  gap: 16px;
}
.json-error {
  margin-top: 16px;
}
.search {
  width: 260px;
}
.group-select {
  width: 100%;
}
.spacer {
  flex: 1;
}
.filters .el-button + .el-button {
  margin-left: 0;
}
.changed {
  margin-left: 10px;
}
.feature {
  display: block;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.parameter-preview {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  overflow-wrap: anywhere;
}
.pagination {
  justify-content: flex-end;
  margin-top: 24px;
}
.rule-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  margin-bottom: 22px;
}
.description {
  margin-bottom: 24px;
  line-height: 1.7;
  color: var(--el-text-color-secondary);
}
.parameter-editor {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
}
.parameter-editor .el-input,
.parameter-editor .el-textarea {
  flex: 1;
}
.source {
  margin: 16px 0;
  font-size: 12px;
  overflow-wrap: anywhere;
}
pre {
  padding: 12px;
  margin-top: 8px;
  background: var(--el-fill-color-light);
  white-space: pre-wrap;
}
</style>
