<template>
  <div class="tree panel suggest-tree">
    <div class="panel-head">
      <h2>{{ heading }}</h2>
      <button
        v-if="initialIndex"
        type="button"
        class="tree-eye tree-bulk-eye"
        :class="{ off: allHidden }"
        :title="allHidden ? '一键显示全部目录图书' : '一键隐藏全部目录图书'"
        @click="toggleAllVisibility"
      >{{ allHidden ? "🙈" : "👁" }}</button>
    </div>
    <div class="tree-item" :class="{ active: !selected }" @click="emit('select', '')">
      <strong>全部</strong>
    </div>
    <SuggestNodes
      :nodes="tree"
      :selected="selected"
      :opened="opened"
      :flat="flat || initialIndex"
      :show-visibility="initialIndex"
      @select="emit('select', $event)"
      @toggle="toggle"
      @visibility="toggleVisibility"
    />
    <p v-if="!items.length" class="muted">{{ emptyText }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, ref, watch } from "vue";
import { api } from "../api";

type SuggestItem = { name: string; count: number; books_hidden?: number };
type SuggestNode = SuggestItem & { children: SuggestNode[] };

const props = withDefaults(
  defineProps<{
    items: SuggestItem[];
    selected: string;
    flat?: boolean;
    initialIndex?: boolean;
    heading?: string;
    emptyText?: string;
    store?: string;
  }>(),
  { flat: false, initialIndex: false, heading: "推荐分类", emptyText: "还没有推荐分类。", store: "library" },
);
const emit = defineEmits<{ select: [string]; visibility: [] }>();
const opened = ref<Record<string, boolean>>({});
const localHidden = ref<Record<string, number>>({});

watch(
  () => props.items,
  (items) => {
    const next: Record<string, number> = {};
    for (const item of items) next[item.name] = Number(item.books_hidden || 0);
    localHidden.value = next;
  },
  { immediate: true },
);

const tree = computed(() => {
  if (props.initialIndex || props.flat) return buildFlatTree(props.items, localHidden.value);
  return buildSuggestTree(props.items);
});

const allHidden = computed(() => {
  if (!props.items.length) return false;
  return props.items.every((item) => !!Number(localHidden.value[item.name] ?? item.books_hidden ?? 0));
});

watch(
  () => props.selected,
  (name) => {
    if (!name) return;
    if (props.flat || props.initialIndex) return;
    const path = findPath(tree.value, name);
    if (!path) return;
    const next = { ...opened.value };
    path.slice(0, -1).forEach((node) => {
      next[node.name] = true;
    });
    opened.value = next;
  },
  { immediate: true },
);

function toggle(name: string) {
  opened.value = { ...opened.value, [name]: !opened.value[name] };
}

function displayName(name: string) {
  if (name === "#" || name.startsWith("#/")) return "其他";
  return name;
}

function isActive(selected: string, name: string) {
  if (selected === name) return true;
  if (name === "#" && (selected === "#" || selected.startsWith("#/"))) return true;
  return false;
}

async function setVisibility(key: string | null, hidden: boolean) {
  await api(`/api/title-initials/visibility?store=${props.store || "library"}`, {
    method: "POST",
    body: JSON.stringify({ books_hidden: hidden, key }),
  });
  const value = hidden ? 1 : 0;
  if (key == null) {
    const next: Record<string, number> = {};
    for (const item of props.items) next[item.name] = value;
    localHidden.value = next;
  } else {
    localHidden.value = { ...localHidden.value, [key]: value };
  }
  emit("visibility");
}

async function toggleVisibility(name: string) {
  const hidden = !Number(localHidden.value[name] || 0);
  await setVisibility(name, hidden);
}

async function toggleAllVisibility() {
  await setVisibility(null, !allHidden.value);
}

const SuggestNodes = defineComponent({
  name: "SuggestNodes",
  props: {
    nodes: { type: Array, required: true },
    selected: { type: String, default: "" },
    opened: { type: Object, required: true },
    flat: { type: Boolean, default: false },
    showVisibility: { type: Boolean, default: false },
  },
  emits: ["select", "toggle", "visibility"],
  setup(nodeProps, { emit: nodeEmit }) {
    return () =>
      h(
        "div",
        (nodeProps.nodes as SuggestNode[]).map((node) =>
          h("div", { key: node.name }, [
            h(
              "div",
              {
                class: [
                  "tree-item",
                  {
                    active: isActive(nodeProps.selected, node.name),
                    dimmed: !!Number(node.books_hidden || 0),
                  },
                ],
                title: `${displayName(node.name)}（${node.count}）`,
                onClick: () => nodeEmit("select", node.name),
              },
              [
                nodeProps.flat
                  ? h("span", { class: "tree-toggle tree-leaf" }, "📁")
                  : node.children.length
                    ? h(
                        "button",
                        {
                          class: "tree-toggle",
                          type: "button",
                          title: nodeProps.opened[node.name] ? "收起" : "展开",
                          onClick: (event: Event) => {
                            event.stopPropagation();
                            nodeEmit("toggle", node.name);
                          },
                        },
                        nodeProps.opened[node.name] ? "📂" : "📁",
                      )
                    : h("span", { class: "tree-toggle tree-leaf" }, "📁"),
                h("span", { class: "suggest-name" }, displayName(node.name)),
                h("span", { class: "suggest-count" }, String(node.count)),
                nodeProps.showVisibility
                  ? h(
                      "button",
                      {
                        class: ["tree-eye", { off: !!Number(node.books_hidden || 0) }],
                        type: "button",
                        title: Number(node.books_hidden || 0) ? "显示该目录图书" : "隐藏该目录图书",
                        onClick: (event: Event) => {
                          event.stopPropagation();
                          nodeEmit("visibility", node.name);
                        },
                      },
                      Number(node.books_hidden || 0) ? "🙈" : "👁",
                    )
                  : null,
              ],
            ),
            !nodeProps.flat && node.children.length && nodeProps.opened[node.name]
              ? h("div", { class: "tree-children" }, [
                  h(SuggestNodes, {
                    nodes: node.children,
                    selected: nodeProps.selected,
                    opened: nodeProps.opened,
                    flat: false,
                    showVisibility: nodeProps.showVisibility,
                    onSelect: (name: string) => nodeEmit("select", name),
                    onToggle: (name: string) => nodeEmit("toggle", name),
                    onVisibility: (name: string) => nodeEmit("visibility", name),
                  }),
                ])
              : null,
          ]),
        ),
      );
  },
});

function codeOf(name: string) {
  const matched = name.match(/^[A-Za-z][A-Za-z0-9.]*/);
  return matched ? matched[0] : "";
}

function buildFlatTree(items: SuggestItem[], hiddenMap: Record<string, number> = {}): SuggestNode[] {
  const rank = (name: string) => {
    if (/^\d$/.test(name)) return 1;
    if (name === "#" || name.startsWith("#/")) return 2;
    return 0;
  };
  return [...items]
    .sort((a, b) => rank(a.name) - rank(b.name) || a.name.localeCompare(b.name, "en"))
    .map((item) => ({
      ...item,
      books_hidden: Number(hiddenMap[item.name] ?? item.books_hidden ?? 0),
      children: [],
    }));
}

function buildSuggestTree(items: SuggestItem[]): SuggestNode[] {
  const rows = items.map((item) => ({ ...item, code: codeOf(item.name) }));
  const byCode = new Map<string, string>();
  rows.forEach((row) => {
    if (row.code && !byCode.has(row.code)) byCode.set(row.code, row.name);
  });
  const codes = [...byCode.keys()].sort((a, b) => b.length - a.length);
  const parentOf = new Map<string, string>();
  for (const code of byCode.keys()) {
    let parent = "";
    for (const other of codes) {
      if (other !== code && other.length < code.length && code.startsWith(other) && other.length > parent.length) parent = other;
    }
    if (parent) parentOf.set(code, parent);
  }
  const nodes = new Map<string, SuggestNode>();
  rows.forEach((row) => {
    nodes.set(row.code || row.name, { name: row.name, count: row.count, children: [] });
  });
  const roots: SuggestNode[] = [];
  rows.forEach((row) => {
    const node = nodes.get(row.code || row.name);
    if (!node) return;
    const parent = row.code ? parentOf.get(row.code) : "";
    const parentNode = parent ? nodes.get(parent) : undefined;
    if (parentNode && parentNode !== node) parentNode.children.push(node);
    else roots.push(node);
  });
  const sortNodes = (list: SuggestNode[]) => {
    list.sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "zh"));
    list.forEach((node) => sortNodes(node.children));
  };
  sortNodes(roots);
  return roots;
}

function findPath(nodes: SuggestNode[], name: string, trail: SuggestNode[] = []): SuggestNode[] | null {
  for (const node of nodes) {
    const next = [...trail, node];
    if (node.name === name) return next;
    const found = findPath(node.children, name, next);
    if (found) return found;
  }
  return null;
}
</script>
