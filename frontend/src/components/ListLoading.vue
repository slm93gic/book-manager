<template>
  <div v-if="show" class="list-loading" :class="{ soft: soft }" role="status" aria-live="polite">
    <span class="btn-spinner dark" aria-hidden="true"></span>
    <span>{{ text }}</span>
  </div>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    show?: boolean;
    text?: string;
    soft?: boolean;
  }>(),
  { show: false, text: "加载中…", soft: false },
);
</script>
