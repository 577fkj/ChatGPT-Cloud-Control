<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { api, type ReplayReview } from "@/api/cloud";
import JsonEditor from "@/components/JsonEditor/index.vue";

const props = defineProps<{ review: ReplayReview }>();
const emit = defineEmits<{ applied: [] }>();
const choices = ref<Record<string, "local" | "cloud">>({});
const defaultChoice = ref<"local" | "cloud">("local");
const search = ref("");
const kind = ref("");
const page = ref(1);
const busy = ref(false);
const kinds = { added: "新增", removed: "删除", changed: "修改" };
const sections: Record<string, string> = {
  feature_gates: "功能开关",
  dynamic_configs: "动态配置",
  layer_configs: "层配置",
  response: "响应参数"
};
const identity = (row: { section: string; id: string }) =>
  `${row.section}/${row.id}`;
const filtered = computed(() =>
  props.review.items.filter(
    row =>
      (!kind.value || row.kind === kind.value) &&
      `${row.id} ${row.name} ${row.title} ${row.changes.map(change => change.path.join("."))}`
        .toLowerCase()
        .includes(search.value.toLowerCase())
  )
);
const visible = computed(() =>
  filtered.value.slice((page.value - 1) * 10, page.value * 10)
);
watch(
  () => props.review.id,
  () => {
    choices.value = {};
    defaultChoice.value = "local";
    page.value = 1;
  },
  { immediate: true }
);
watch([search, kind], () => {
  page.value = 1;
});
function chooseAll(choice: "local" | "cloud") {
  defaultChoice.value = choice;
  choices.value = Object.fromEntries(
    props.review.items.map(row => [identity(row), choice])
  );
}
async function apply() {
  busy.value = true;
  try {
    await api("post", "replay-review", {
      reviewId: props.review.id,
      revision: props.review.revision,
      defaultChoice: defaultChoice.value,
      choices: props.review.items.map(row => ({
        section: row.section,
        id: row.id,
        choice: choices.value[identity(row)] ?? defaultChoice.value
      }))
    });
    ElMessage.success("配置选择已保存");
    emit("applied");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="review-toolbar">
    <div class="summary">
      <el-tag type="success">新增 {{ review.summary.added }}</el-tag
      ><el-tag type="danger">删除 {{ review.summary.removed }}</el-tag
      ><el-tag type="warning">修改 {{ review.summary.changed }}</el-tag>
    </div>
    <div class="bulk">
      <el-button :disabled="busy" @click="chooseAll('local')"
        >全部采用本地</el-button
      ><el-button :disabled="busy" @click="chooseAll('cloud')"
        >全部采用云端</el-button
      >
    </div>
  </div>
  <el-alert
    v-if="review.requiresFullChoice"
    title="配置名称格式不同，请统一选择本地或云端配置。"
    type="warning"
    :closable="false"
    class="format-warning"
  />
  <div class="filters">
    <el-input
      v-model="search"
      placeholder="搜索 ID、名称或 JSON key"
      clearable
    /><el-select v-model="kind" aria-label="差异类型"
      ><el-option label="全部差异" value="" /><el-option
        v-for="(label, key) in kinds"
        :key="key"
        :label="label"
        :value="key"
    /></el-select>
  </div>
  <el-empty
    v-if="!filtered.length"
    :description="review.items.length ? '没有匹配的差异' : '配置内容一致'"
  />
  <div
    v-for="row in visible"
    :key="identity(row)"
    class="rule-diff"
    :data-rule="identity(row)"
  >
    <div class="rule-heading">
      <div>
        <el-tag
          :type="
            row.kind === 'added'
              ? 'success'
              : row.kind === 'removed'
                ? 'danger'
                : 'warning'
          "
          >{{ kinds[row.kind] }}</el-tag><span>{{
          row.name || row.title || row.id
        }}</span
        ><code v-if="row.name || row.title">{{ row.id }}</code
        ><span class="section">{{ sections[row.section] }}</span>
      </div>
      <el-radio-group
        :model-value="choices[identity(row)] ?? defaultChoice"
        :disabled="busy || review.requiresFullChoice"
        :aria-label="`${row.id} 配置来源`"
        @update:model-value="
          value => (choices[identity(row)] = value as 'local' | 'cloud')
        "
        ><el-radio-button value="local">本地</el-radio-button
        ><el-radio-button value="cloud">云端</el-radio-button></el-radio-group
      >
    </div>
    <div class="diff-panels">
      <div>
        <div class="panel-title">本地</div>
        <JsonEditor
          v-if="row.localExists"
          :model-value="JSON.stringify(row.localDocument, null, 2)"
          :descriptions="row.descriptions"
          :changed-paths="row.changes.map(change => change.path)"
          side="local"
          readonly
          fill
          :label="`${row.id} 本地 JSON`"
        />
        <div v-else class="missing">无此配置</div>
      </div>
      <div>
        <div class="panel-title">云端</div>
        <JsonEditor
          v-if="row.cloudExists"
          :model-value="JSON.stringify(row.cloudDocument, null, 2)"
          :descriptions="row.descriptions"
          :changed-paths="row.changes.map(change => change.path)"
          side="cloud"
          readonly
          fill
          :label="`${row.id} 云端 JSON`"
        />
        <div v-else class="missing">无此配置</div>
      </div>
    </div>
  </div>
  <div class="review-footer">
    <el-pagination
      v-model:current-page="page"
      :total="filtered.length"
      :page-size="10"
      layout="total, prev, pager, next"
    /><el-button type="primary" :loading="busy" @click="apply"
      >确认采用</el-button
    >
  </div>
</template>

<style scoped>
.review-toolbar,
.rule-heading,
.review-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.summary,
.bulk,
.rule-heading > div {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.filters {
  display: flex;
  gap: 12px;
  margin: 20px 0;
}
.filters .el-select {
  width: 140px;
  flex-shrink: 0;
}
.format-warning {
  margin-top: 16px;
}
.rule-diff {
  margin-bottom: 24px;
}
.rule-heading {
  margin-bottom: 12px;
}
.section,
code {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.diff-panels {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
}
.diff-panels .json-editor {
  height: clamp(180px, 30vh, 360px);
}
.panel-title {
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.missing {
  padding: 32px;
  border: 1px dashed var(--el-border-color);
  color: var(--el-text-color-secondary);
}
.review-footer {
  position: sticky;
  bottom: 0;
  padding: 16px 0;
  border-top: 1px solid var(--el-border-color);
  background: var(--el-bg-color);
}
.bulk .el-button + .el-button {
  margin-left: 0;
}
@media (max-width: 760px) {
  .diff-panels {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
