<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import {
  api,
  type PresetGroup,
  type PresetOption,
  type PresetSummary
} from "@/api/cloud";
import JsonEditor from "@/components/JsonEditor/index.vue";

defineOptions({ name: "PresetRules" });
const summary = ref<PresetSummary>({ shared: [], versions: [] });
const options = ref<PresetOption[]>([]);
const loading = ref(false);
const searching = ref(false);
const removing = ref("");
const saving = ref(false);
const dialog = ref(false);
const editing = ref<PresetGroup>();
const feature = ref("");
const booleanValue = ref(false);
const jsonText = ref("{}");
const jsonError = ref("");
const groups = computed(() => [
  ...(summary.value.shared.length
    ? [{ title: "跨版本共用", features: summary.value.shared }]
    : []),
  ...summary.value.versions.map(version => ({
    title: version.version + " 专属",
    features: version.features
  }))
]);
const optionList = computed(() =>
  options.value.map(option => ({
    value: option.feature,
    label: (option.name || option.id) + " · " + option.feature
  }))
);
const selected = computed(
  () =>
    editing.value ??
    options.value.find(option => option.feature === feature.value)
);
const isBoolean = computed(() => {
  const selectedFeature = selected.value;
  return selectedFeature
    ? "section" in selectedFeature
      ? selectedFeature.section === "feature_gates"
      : selectedFeature.items[0]?.section === "feature_gates"
    : false;
});
watch([selected], () => {
  const value =
    selected.value && "value" in selected.value
      ? selected.value.value
      : undefined;
  booleanValue.value = typeof value === "boolean" ? value : false;
  jsonText.value = JSON.stringify(value ?? {}, null, 2);
  jsonError.value = "";
});
async function searchOptions(query: string) {
  if (!query.trim()) {
    options.value = [];
    return;
  }
  searching.value = true;
  try {
    options.value = await api<PresetOption[]>("get", "presets/options", {
      q: query
    });
  } catch {
    options.value = [];
  } finally {
    searching.value = false;
  }
}
async function load() {
  loading.value = true;
  try {
    summary.value = await api<PresetSummary>("get", "presets");
  } catch {
  } finally {
    loading.value = false;
  }
}
function open(group?: PresetGroup) {
  editing.value = group;
  feature.value = group?.feature ?? "";
  booleanValue.value = typeof group?.value === "boolean" ? group.value : false;
  jsonText.value = JSON.stringify(group?.value ?? {}, null, 2);
  dialog.value = true;
}
async function save() {
  if (saving.value || !selected.value) return;
  let value: boolean | Record<string, unknown> = booleanValue.value;
  if (!isBoolean.value) {
    try {
      value = JSON.parse(jsonText.value);
      if (value === null || typeof value !== "object" || Array.isArray(value))
        throw new Error("预设内容必须为 JSON 对象");
    } catch (error) {
      jsonError.value = (error as Error).message;
      return;
    }
  }
  saving.value = true;
  try {
    const selectedFeature =
      "feature" in selected.value ? selected.value.feature : feature.value;
    await api("put", "presets", { feature: selectedFeature, value });
    dialog.value = false;
    ElMessage.success("已保存");
    await load();
  } catch {
    ElMessage.error("预设保存失败");
  } finally {
    saving.value = false;
  }
}
async function remove(group: PresetGroup) {
  if (removing.value) return;
  removing.value = group.feature;
  try {
    await api("delete", "presets?feature=" + encodeURIComponent(group.feature));
    await load();
  } catch {
  } finally {
    removing.value = "";
  }
}
onMounted(load);
</script>

<template>
  <el-card shadow="never">
    <template #header>
      <div class="toolbar">
        <span>预设规则</span>
        <div class="actions">
          <el-button :loading="loading" @click="load">刷新</el-button>
          <el-button type="primary" :disabled="loading" @click="open()"
            >新增</el-button
          >
        </div>
      </div>
    </template>
    <div v-loading="loading">
      <el-empty v-if="!groups.length" description="没有预设条目" />
      <section v-for="group in groups" :key="group.title" class="preset-group">
        <h3>{{ group.title }}</h3>
        <el-table :data="group.features" row-key="feature">
          <el-table-column type="expand">
            <template #default="{ row }">
              <el-table
                :data="row.items"
                :row-key="
                  item => item.version + '/' + item.section + '/' + item.id
                "
                class="items"
              >
                <el-table-column prop="version" label="版本" min-width="150" />
                <el-table-column prop="id" label="ID" min-width="180" />
                <el-table-column
                  prop="name"
                  label="功能中文名"
                  min-width="200"
                />
              </el-table>
            </template>
          </el-table-column>
          <el-table-column label="功能" min-width="260">
            <template #default="{ row }">
              <div>{{ row.name || row.items[0].id }}</div>
              <code class="feature-key">{{ row.feature }}</code>
            </template>
          </el-table-column>
          <el-table-column label="配置内容" min-width="200">
            <template #default="{ row }">
              <el-tag
                v-if="typeof row.value === 'boolean'"
                :type="row.value ? 'success' : 'info'"
                >{{ row.value ? "true" : "false" }}</el-tag
              >
              <code v-else class="value">{{ JSON.stringify(row.value) }}</code>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="175" fixed="right">
            <template #default="{ row }">
              <el-button
                link
                type="primary"
                :disabled="!!removing"
                @click="open(row as PresetGroup)"
                >编辑</el-button
              >
              <el-button
                v-if="row.overridden"
                link
                :type="row.builtin ? 'primary' : 'danger'"
                :loading="removing === row.feature"
                :disabled="!!removing && removing !== row.feature"
                @click="remove(row as PresetGroup)"
                >{{ row.builtin ? "恢复默认" : "移除" }}</el-button
              >
            </template>
          </el-table-column>
        </el-table>
      </section>
    </div>
  </el-card>
  <el-dialog
    v-model="dialog"
    :title="editing ? '编辑预设' : '新增预设'"
    width="min(760px, 96vw)"
    destroy-on-close
    :close-on-click-modal="!saving"
    :close-on-press-escape="!saving"
    :show-close="!saving"
  >
    <el-form label-position="top" :disabled="saving">
      <el-form-item label="功能">
        <el-input
          v-if="editing"
          :model-value="editing.name || editing.feature"
          readonly
        />
        <el-select-v2
          v-else
          v-model="feature"
          :options="optionList"
          filterable
          remote
          :remote-method="searchOptions"
          :loading="searching"
          aria-label="功能"
          class="feature-select"
        />
      </el-form-item>
      <el-form-item v-if="selected" label="配置内容">
        <el-switch
          v-if="isBoolean"
          v-model="booleanValue"
          aria-label="预设值"
        />
        <JsonEditor
          v-else
          v-model="jsonText"
          label="预设内容 JSON"
          :readonly="saving"
        />
      </el-form-item>
      <el-alert
        v-if="jsonError"
        :title="jsonError"
        type="error"
        :closable="false"
      />
    </el-form>
    <template #footer>
      <el-button :disabled="saving" @click="dialog = false">取消</el-button>
      <el-button
        type="primary"
        :disabled="!selected"
        :loading="saving"
        @click="save"
        >保存</el-button
      >
    </template>
  </el-dialog>
</template>

<style scoped>
.toolbar,
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}

.toolbar {
  justify-content: space-between;
}

.actions .el-button + .el-button {
  margin-left: 0;
}

.preset-group + .preset-group {
  margin-top: 28px;
}

.preset-group h3 {
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 600;
}

.feature-key {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  overflow-wrap: anywhere;
}

.value {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 3;
  font-size: 12px;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
}

.items {
  margin: 12px 0;
}

.feature-select {
  width: 100%;
}
</style>
