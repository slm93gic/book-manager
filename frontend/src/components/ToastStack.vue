<template>
  <div class="toast-stack" aria-live="polite" aria-relevant="additions">
    <transition-group name="toast-card">
      <article
        v-for="item in items"
        :key="item.id"
        class="toast-card"
        :data-kind="item.kind"
        role="status"
        @click="dismissToast(item.id)"
      >
        <p class="toast-card-text toast-card-pre">{{ item.text }}</p>
        <span class="toast-card-time">{{ when(item.createdAt) }}</span>
      </article>
    </transition-group>
    <transition-group name="toast-card">
      <article
        v-for="card in progress"
        :key="card.id"
        class="toast-card toast-progress"
        :data-status="card.status || 'running'"
        role="status"
      >
        <div class="toast-progress-head">
          <p class="toast-card-text">{{ card.title }}</p>
          <router-link v-if="card.href" class="toast-progress-link" :to="card.href">查看</router-link>
        </div>
        <div
          class="job-track toast-progress-track"
          :class="{ indeterminate: card.percent === null }"
          role="progressbar"
          :aria-valuenow="card.percent ?? 0"
          aria-valuemin="0"
          aria-valuemax="100"
        >
          <div class="job-fill" :style="{ width: card.percent === null ? '40%' : `${card.percent}%` }"></div>
        </div>
        <p v-if="card.detail" class="toast-progress-detail">{{ card.detail }}</p>
      </article>
    </transition-group>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { dismissToast, toastState } from "../toast";

const items = computed(() => toastState.items);
const progress = computed(() => toastState.progress);

function when(ts: number) {
  const date = new Date(ts);
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  const ss = String(date.getSeconds()).padStart(2, "0");
  return `${hh}:${mm}:${ss}`;
}
</script>
