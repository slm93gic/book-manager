<template>
  <div class="tree panel" :aria-busy="loading">
    <div class="panel-head">
      <h2>目录</h2>
      <button
        v-if="showVisibility"
        type="button"
        class="tree-eye tree-bulk-eye"
        :class="{ off: allHidden }"
        :title="allHidden ? '一键显示全部目录图书' : '一键隐藏全部目录图书'"
        :disabled="loading"
        @click="toggleAllVisibility"
      >{{ allHidden ? "🙈" : "👁" }}</button>
    </div>
    <ListLoading :show="loading" />
    <div
      class="tree-item"
      :class="{ active: selectedId === root?.id, over: overId === root?.id }"
      v-if="root"
      @click="$emit('select', root)"
      @dragover.prevent="overId = root.id"
      @dragleave="overId = null"
      @drop.prevent="drop(root)"
    >
      <strong>{{ root.name || (store === "shelf" ? "books" : "书库") }}</strong>
    </div>
    <TreeNodes
      :nodes="nodes"
      :selected-id="selectedId"
      :over-id="overId"
      :show-visibility="showVisibility"
      @select="$emit('select', $event)"
      @hover="overId = $event"
      @drop="drop"
      @visibility="onVisibility"
    />
    <p v-if="!loading && !root" class="muted">{{ store === "shelf" ? "books 下还没有分类。" : "扫描之后这里会显示分类目录。" }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, onMounted, ref } from "vue";
import ListLoading from "./ListLoading.vue";
import { api, type FolderNode } from "../api";

const props = defineProps<{ selectedId: number | null; store?: string }>();
const emit = defineEmits<{ select: [FolderNode]; dropBooks: [FolderNode]; visibility: [] }>();
const root = ref<FolderNode | null>(null);
const nodes = ref<Array<FolderNode & { children?: FolderNode[]; open?: boolean }>>([]);
const overId = ref<number | null>(null);
const loading = ref(false);
const showVisibility = computed(() => (props.store || "library") === "shelf");
const folderStore = computed(() => props.store || "library");
const allHidden = computed(
  () => nodes.value.length > 0 && nodes.value.every((item) => !!Number(item.books_hidden || 0)),
);

async function load() {
  loading.value = true;
  try {
    const data = await api<{ items: FolderNode[]; root: FolderNode | null }>(
      `/api/folders?store=${folderStore.value}`,
    );
    root.value = data.root;
    nodes.value = data.items;
  } catch {
    root.value = null;
    nodes.value = [];
  } finally {
    loading.value = false;
  }
}

function drop(node: FolderNode) {
  overId.value = null;
  emit("dropBooks", node);
}

function onVisibility(node: FolderNode) {
  nodes.value = nodes.value.map((item) =>
    item.id === node.id ? { ...item, books_hidden: node.books_hidden } : item,
  );
  emit("visibility");
}

async function setAllVisibility(hidden: boolean) {
  await api(`/api/folders/visibility?store=${folderStore.value}`, {
    method: "POST",
    body: JSON.stringify({ books_hidden: hidden }),
  });
  const value = hidden ? 1 : 0;
  nodes.value = nodes.value.map((item) => ({ ...item, books_hidden: value }));
  emit("visibility");
  await load();
}

async function toggleAllVisibility() {
  await setAllVisibility(!allHidden.value);
}

onMounted(load);
defineExpose({ reload: load, setAllVisibility, toggleAllVisibility, allHidden });

const TreeNodes = defineComponent({
  name: "TreeNodes",
  props: {
    nodes: { type: Array, required: true },
    selectedId: { type: Number, default: null },
    overId: { type: Number, default: null },
    showVisibility: { type: Boolean, default: false },
  },
  emits: ["select", "hover", "drop", "visibility"],
  setup(props, { emit: nodeEmit }) {
    const opened = ref<Record<number, FolderNode[]>>({});
    const eyeTick = ref(0);
    async function toggle(node: FolderNode) {
      if (opened.value[node.id]) {
        delete opened.value[node.id];
        opened.value = { ...opened.value };
        return;
      }
      const data = await api<{ items: FolderNode[] }>(`/api/folders?parent_id=${node.id}&store=${folderStore.value}`);
      opened.value = { ...opened.value, [node.id]: data.items };
    }
    async function toggleVisibility(node: FolderNode, event: Event) {
      event.stopPropagation();
      const next = !Number(node.books_hidden || 0);
      const updated = await api<FolderNode>(`/api/folders/${node.id}?store=${folderStore.value}`, {
        method: "PATCH",
        body: JSON.stringify({ books_hidden: next }),
      });
      const hidden = updated.books_hidden ?? (next ? 1 : 0);
      node.books_hidden = hidden;
      const patch = (list: FolderNode[]) => list.map((item) => (item.id === node.id ? { ...item, books_hidden: hidden } : item));
      opened.value = Object.fromEntries(
        Object.entries(opened.value).map(([key, list]) => [Number(key), patch(list as FolderNode[])]),
      );
      eyeTick.value += 1;
      nodeEmit("visibility", { ...node, books_hidden: hidden });
    }
    return () => {
      eyeTick.value;
      return h(
        "div",
        props.nodes.map((node) =>
          h("div", { key: (node as FolderNode).id }, [
            h(
              "div",
              {
                class: [
                  "tree-item",
                  {
                    active: props.selectedId === (node as FolderNode).id,
                    over: props.overId === (node as FolderNode).id,
                    dimmed: !!Number((node as FolderNode).books_hidden || 0),
                  },
                ],
                onClick: () => nodeEmit("select", node),
                onDragover: (event: DragEvent) => {
                  event.preventDefault();
                  nodeEmit("hover", (node as FolderNode).id);
                },
                onDrop: (event: DragEvent) => {
                  event.preventDefault();
                  nodeEmit("drop", node);
                },
              },
              [
                h(
                  "button",
                  {
                    class: "tree-toggle",
                    type: "button",
                    title: opened.value[(node as FolderNode).id] ? "收起" : "展开",
                    onClick: (event: Event) => {
                      event.stopPropagation();
                      toggle(node as FolderNode);
                    },
                  },
                  opened.value[(node as FolderNode).id] ? "📂" : "📁",
                ),
                h("span", { class: "tree-name" }, (node as FolderNode).name),
                props.showVisibility
                  ? h(
                      "button",
                      {
                        class: ["tree-eye", { off: !!Number((node as FolderNode).books_hidden || 0) }],
                        type: "button",
                        title: Number((node as FolderNode).books_hidden || 0) ? "显示该目录图书" : "隐藏该目录图书",
                        onClick: (event: Event) => toggleVisibility(node as FolderNode, event),
                      },
                      Number((node as FolderNode).books_hidden || 0) ? "🙈" : "👁",
                    )
                  : null,
              ],
            ),
            opened.value[(node as FolderNode).id]
              ? h(TreeNodes, {
                  nodes: opened.value[(node as FolderNode).id],
                  selectedId: props.selectedId,
                  overId: props.overId,
                  showVisibility: props.showVisibility,
                  onSelect: (child: FolderNode) => nodeEmit("select", child),
                  onHover: (id: number) => nodeEmit("hover", id),
                  onDrop: (child: FolderNode) => nodeEmit("drop", child),
                  onVisibility: (child: FolderNode) => nodeEmit("visibility", child),
                })
              : null,
          ]),
        ),
      );
    };
  },
});
</script>
