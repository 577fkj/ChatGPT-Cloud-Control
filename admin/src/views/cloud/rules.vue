<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import {
  api,
  download,
  type Rule,
  type Parameter,
  type JsonRule
} from "@/api/cloud";
import JsonEditor from "@/components/JsonEditor/index.vue";

defineOptions({ name: "CloudRules" });
const filter = reactive({
  section: "",
  q: "",
  overridden: false,
  page: 1,
  limit: 25
});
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
const jsonSelected = ref<Rule>();
const jsonError = ref("");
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
    const result = await api<{ items: Rule[]; total: number }>(
      "get",
      "rules",
      filter
    );
    rows.value = result.items;
    total.value = result.total;
  } finally {
    loading.value = false;
  }
}
function search() {
  filter.page = 1;
  load();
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
  saving.value = true;
  try {
    await api("put", "overrides", {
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
  await api("delete", "overrides", {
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
}
function setJson(result: JsonRule) {
  jsonData.value = result;
  jsonText.value = JSON.stringify(result.document, null, 2);
  jsonError.value = "";
}
async function openJson(row: Rule) {
  jsonSelected.value = row;
  setJson(await api<JsonRule>("get", `rules/${row.section}/${row.id}/json`));
  jsonDrawer.value = true;
}
async function reloadJson() {
  if (jsonSelected.value) await openJson(jsonSelected.value);
}
async function saveJson(restore = false) {
  if (!jsonSelected.value || !jsonData.value) return;
  let document: any;
  if (!restore) {
    try {
      document = JSON.parse(jsonText.value);
    } catch (error) {
      jsonError.value = `JSON 格式无效：${(error as Error).message}`;
      return;
    }
  }
  saving.value = true;
  try {
    const row = jsonSelected.value;
    setJson(
      await api<JsonRule>(
        restore ? "delete" : "put",
        `rules/${row.section}/${row.id}/json`,
        { document, revision: jsonData.value.revision }
      )
    );
    ElMessage.success(restore ? "已恢复云端值" : "JSON 已保存");
    await load();
  } finally {
    saving.value = false;
  }
}
onMounted(() => load().catch(() => {}));
</script>

<template>
  <el-card shadow="never">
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
        placeholder="搜索 ID、名称或参数"
        clearable
        class="search"
        @keyup.enter="search"
        @clear="search"
      />
      <el-button @click="search">搜索</el-button
      ><el-checkbox v-model="filter.overridden" @change="search"
        >已修改</el-checkbox
      >
      <div class="spacer" />
      <el-button @click="download('rules/export', 'rules.json')"
        >导出规则 JSON</el-button
      ><el-button @click="download('config', 'initialize.json')"
        >导出配置</el-button
      >
    </div>
    <el-table
      v-loading="loading"
      :data="rows"
      :row-key="row => row.section + '/' + row.id"
    >
      <el-table-column prop="id" label="ID" width="135" />
      <el-table-column label="功能" min-width="250"
        ><template #default="{ row }"
          ><span>{{ row.name || row.title || "—" }}</span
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
      <el-table-column label="操作" width="200" fixed="right"
        ><template #default="{ row }"
          ><el-button link type="primary" @click="open(row as Rule)"
            >配置</el-button
          ><el-button link type="primary" @click="openJson(row as Rule)"
            >编辑 JSON</el-button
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
      :total="total"
      :page-size="filter.limit"
      layout="total, prev, pager, next"
      class="pagination"
      @current-change="load"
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
              @click="saveDraft(parameter)"
              >保存</el-button
            ><el-button
              v-if="parameter.overridden"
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
  <el-drawer
    v-model="jsonDrawer"
    :title="`编辑 JSON · ${jsonSelected?.name || jsonSelected?.title || jsonSelected?.id}`"
    size="min(920px, 96vw)"
    destroy-on-close
  >
    <template v-if="jsonData">
      <JsonEditor
        v-model="jsonText"
        :descriptions="jsonData.descriptions"
        :readonly="saving"
        label="规则 JSON 编辑器"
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
      ><el-button :disabled="saving" @click="reloadJson">重新载入</el-button
      ><el-button :disabled="saving" @click="saveJson(true)"
        >恢复云端值</el-button
      ><el-button type="primary" :loading="saving" @click="saveJson(false)"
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
.json-error {
  margin-top: 16px;
}
.search {
  width: 260px;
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
