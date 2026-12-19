<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { basicSetup } from "codemirror";
import { json } from "@codemirror/lang-json";
import { syntaxTree } from "@codemirror/language";
import { Compartment, EditorState } from "@codemirror/state";
import { Decoration, EditorView, hoverTooltip } from "@codemirror/view";

const props = withDefaults(
  defineProps<{
    modelValue: string;
    descriptions?: Record<string, string>;
    readonly?: boolean;
    changedPaths?: string[][];
    side?: "local" | "cloud";
    label?: string;
    fill?: boolean;
  }>(),
  {
    descriptions: () => ({}),
    changedPaths: () => [],
    readonly: false,
    fill: false,
    label: "JSON 编辑器"
  }
);
const emit = defineEmits<{ "update:modelValue": [value: string] }>();
const host = ref<HTMLElement>();
const editing = new Compartment();
const highlights = new Compartment();
let view: EditorView | undefined;

function keyTokens(state: EditorState) {
  const tokens: { from: number; to: number; path: string[] }[] = [];
  function visit(node: any, path: string[]) {
    if (node.name === "Object") {
      for (
        let property = node.firstChild;
        property;
        property = property.nextSibling
      ) {
        if (property.name !== "Property") continue;
        const key = property.getChild("PropertyName");
        if (!key) continue;
        let name: string;
        try {
          name = JSON.parse(state.sliceDoc(key.from, key.to));
        } catch {
          continue;
        }
        const current = [...path, name];
        tokens.push({ from: key.from, to: key.to, path: current });
        for (let value = key.nextSibling; value; value = value.nextSibling) {
          if (value.name !== ":") visit(value, current);
        }
      }
    } else if (node.name === "Array") {
      let index = 0;
      for (let value = node.firstChild; value; value = value.nextSibling) {
        if (["[", "]", ","].includes(value.name)) continue;
        visit(value, [...path, String(index++)]);
      }
    } else {
      for (let child = node.firstChild; child; child = child.nextSibling)
        visit(child, path);
    }
  }
  visit(syntaxTree(state).topNode, []);
  return tokens;
}

function diffDecoration() {
  return EditorView.decorations.compute(["doc"], state => {
    const positions = new Set<number>();
    if (props.changedPaths.some(path => path.length === 0)) {
      for (let line = 1; line <= state.doc.lines; line++)
        positions.add(state.doc.line(line).from);
    } else {
      for (const token of keyTokens(state)) {
        if (
          props.changedPaths.some(path => {
            const count = Math.min(path.length, token.path.length);
            return path
              .slice(0, count)
              .every((key, index) => key === token.path[index]);
          })
        )
          positions.add(state.doc.lineAt(token.from).from);
      }
    }
    return Decoration.set(
      [...positions]
        .sort((a, b) => a - b)
        .map(position =>
          Decoration.line({
            class: props.side === "local" ? "json-removed" : "json-added"
          }).range(position)
        )
    );
  });
}

onMounted(() => {
  view = new EditorView({
    parent: host.value,
    state: EditorState.create({
      doc: props.modelValue,
      extensions: [
        basicSetup,
        json(),
        EditorView.decorations.compute(["doc"], state =>
          Decoration.set(
            keyTokens(state).map(token =>
              Decoration.mark({
                class: "json-key",
                attributes: { "data-json-path": JSON.stringify(token.path) }
              }).range(token.from, token.to)
            )
          )
        ),
        EditorView.lineWrapping,
        editing.of(EditorState.readOnly.of(props.readonly)),
        highlights.of(diffDecoration()),
        EditorView.contentAttributes.of({ "aria-label": props.label }),
        EditorView.updateListener.of(update => {
          if (update.docChanged)
            emit("update:modelValue", update.state.doc.toString());
        }),
        hoverTooltip(
          (editor, position) => {
            const token = keyTokens(editor.state).find(
              key => key.from <= position && position <= key.to
            );
            if (!token) return null;
            const description =
              props.descriptions[JSON.stringify(token.path)] ??
              "此字段的具体作用尚未解析。";
            let preview = "";
            try {
              let value = JSON.parse(editor.state.doc.toString());
              for (const key of token.path) value = value?.[key];
              preview = (JSON.stringify(value, null, 2) ?? "").slice(0, 1200);
            } catch {
              preview = "";
            }
            return {
              pos: token.from,
              end: token.to,
              above: true,
              create: () => {
                const dom = document.createElement("div");
                dom.className = "json-key-tooltip";
                dom.textContent = `${description}\n${preview}`;
                return { dom };
              }
            };
          },
          { hoverTime: 250 }
        ),
        EditorView.theme({
          "&": {
            backgroundColor: "var(--el-bg-color)",
            color: "var(--el-text-color-primary)",
            fontSize: "12px"
          },
          ".cm-scroller": {
            fontFamily: "Consolas, monospace"
          },
          ".cm-gutters": {
            backgroundColor: "var(--el-fill-color-light)",
            color: "var(--el-text-color-secondary)",
            borderRight: "1px solid var(--el-border-color)"
          },
          ".cm-activeLine, .cm-activeLineGutter": {
            backgroundColor: "var(--el-fill-color-light)"
          },
          ".cm-tooltip": {
            backgroundColor: "var(--el-bg-color-overlay)",
            border: "1px solid var(--el-border-color)"
          },
          ".json-key": { color: "var(--el-color-primary)" },
          ".json-key-tooltip": {
            padding: "8px 12px",
            maxWidth: "360px",
            whiteSpace: "pre-wrap",
            lineHeight: "1.6"
          },
          ".json-removed": {
            backgroundColor: "var(--el-color-danger-light-9)",
            borderLeft: "3px solid var(--el-color-danger)"
          },
          ".json-added": {
            backgroundColor: "var(--el-color-success-light-9)",
            borderLeft: "3px solid var(--el-color-success)"
          }
        })
      ]
    })
  });
});
watch(
  () => props.modelValue,
  value => {
    if (view && value !== view.state.doc.toString())
      view.dispatch({
        changes: { from: 0, to: view.state.doc.length, insert: value }
      });
  }
);
watch(
  () => props.readonly,
  value =>
    view?.dispatch({
      effects: editing.reconfigure(EditorState.readOnly.of(value))
    })
);
watch(
  () => [props.changedPaths, props.side],
  () => view?.dispatch({ effects: highlights.reconfigure(diffDecoration()) }),
  { deep: true }
);
onBeforeUnmount(() => view?.destroy());
</script>

<template>
  <div ref="host" class="json-editor" :class="{ 'json-editor-fill': fill }" />
</template>

<style scoped>
.json-editor {
  width: 100%;
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
}
.json-editor :deep(.cm-scroller) {
  min-height: 180px;
  max-height: 480px;
  overflow: auto;
}
.json-editor-fill {
  flex: 1;
  height: 100%;
  min-height: 0;
}
.json-editor-fill :deep(.cm-editor) {
  height: 100%;
}
.json-editor-fill :deep(.cm-scroller) {
  min-height: 0;
  max-height: none;
}
</style>
