<template>
  <div class="pager" :class="{ top }">
    <div class="pager-nav">
      <button class="ghost" type="button" :disabled="disabled || page <= 1" @click="go(page - 1)">上一页</button>
      <button class="ghost" type="button" :disabled="disabled || page >= pageCount" @click="go(page + 1)">下一页</button>
    </div>
    <label class="page-label">
      <span class="page-caption">第</span>
      <input
        class="page-jump"
        type="number"
        min="1"
        :max="pageCount"
        :disabled="disabled"
        :aria-label="`跳转到第几页，共 ${pageCount} 页`"
        v-model="draft"
        @keyup.enter="jump"
      />
      <span class="page-caption">/ {{ pageCount }} 页</span>
    </label>
    <span class="page-total">共 {{ total }} {{ unit }}</span>
    <div class="pager-actions">
      <button class="primary" type="button" :disabled="disabled" @click="jump">跳转</button>
      <button class="ghost" type="button" :disabled="disabled" @click="scrollEdge">{{ top ? "底部" : "顶部" }}</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { scrollPageBottom, scrollPageTop } from "../scroll";

const props = defineProps<{
  page: number;
  total: number;
  pageSize: number;
  unit: string;
  top?: boolean;
  disabled?: boolean;
}>();
const emit = defineEmits<{ change: [page: number] }>();
const draft = ref(String(props.page));
const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize) || 1));

watch(
  () => props.page,
  (value) => {
    draft.value = String(value);
  },
);

function scrollEdge() {
  if (props.disabled) return;
  if (props.top) scrollPageBottom();
  else scrollPageTop();
}

function go(next: number) {
  if (props.disabled) return;
  const target = Math.min(pageCount.value, Math.max(1, next));
  if (target !== props.page) emit("change", target);
  scrollPageTop();
}

function jump() {
  if (props.disabled) return;
  const raw = Math.floor(Number(draft.value));
  if (!Number.isFinite(raw) || raw < 1) {
    draft.value = String(props.page);
    scrollPageTop();
    return;
  }
  go(raw);
}
</script>
