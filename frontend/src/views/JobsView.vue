<template>
  <section class="page record-page list-host" :aria-busy="loading">
    <header class="page-head">
      <h1>任务</h1>
      <p v-if="total" class="stat-line"><strong>{{ total }}</strong> 个</p>
    </header>
    <div class="toolbar compact">
      <button class="ghost" :disabled="loading || busy" @click="load()">{{ loading ? "刷新中…" : "刷新" }}</button>
      <button class="danger" :disabled="loading || busy" @click="clearRecords">{{ busy ? "处理中…" : "清空扫描记录" }}</button>
    </div>
    <p v-if="message" class="notice error">{{ message }}</p>
    <ListLoading :show="loading" />
    <p v-if="!jobs.length && !loading" class="empty">没有任务。</p>
    <article v-for="job in jobs" :key="job.id" class="panel job-card" :class="{ live: live(job) }">
      <div class="panel-head">
        <h2>#{{ job.id }} {{ names[job.type] || job.type }}</h2>
        <span class="status-pill" :data-status="job.status">{{ labels[job.status] || job.status }}</span>
      </div>
      <div class="sheet-body">
      <p>{{ job.message }}</p>
      <div v-if="live(job)" class="job-ops">
        <button class="ghost" :disabled="busy || job.status === 'paused'" @click="command(job, 'pause')">暂停</button>
        <button class="ghost" :disabled="busy || job.status !== 'paused'" @click="command(job, 'resume')">继续</button>
        <button class="danger" :disabled="busy" @click="command(job, 'cancel')">取消</button>
      </div>
      <div v-if="percent(job) !== null" class="job-track" role="progressbar" :aria-valuenow="percent(job) ?? 0" aria-valuemin="0" aria-valuemax="100">
        <div class="job-fill" :style="{ width: `${percent(job)}%` }"></div>
      </div>
      <p class="muted" v-if="job.progress && percent(job) !== null">已处理 {{ job.progress.done || 0 }} / {{ job.progress.total || 0 }}，失败 {{ job.progress.failed || 0 }}</p>
      <p class="muted" v-else-if="job.progress">
        阶段 {{ job.progress.phase || "-" }}，目录 {{ job.progress.dirs || 0 }}，图书 {{ job.progress.books || job.progress.moved || 0 }}，已解析 {{ job.progress.parsed || 0 }}，失败 {{ job.progress.failed || 0 }}
      </p>
      <a :href="`/api/jobs/${job.id}/errors`" target="_blank">导出失败明细</a>
      </div>
    </article>
    <Pager v-if="total" :page="page" :total="total" :page-size="pageSize" unit="个" :disabled="loading || busy" @change="load" />
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import ListLoading from "../components/ListLoading.vue";
import Pager from "../components/Pager.vue";
import { api, ApiError, type Job } from "../api";
import { watchToastMessage } from "../toast";

const jobs = ref<Job[]>([]);
const page = ref(1);
const total = ref(0);
const pageSize = 10;
const message = ref("");
watchToastMessage(message);
const loading = ref(false);
const busy = ref(false);
const names: Record<string, string> = { scan: "扫描", move: "移动", delete: "删除", rules: "整理", replace: "替换", ai_fix: "AI修正" };
const labels: Record<string, string> = {
  queued: "排队中",
  running: "进行中",
  paused: "已暂停",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
};

function live(job: Job) {
  return ["queued", "running", "paused"].includes(job.status);
}

function percent(job: Job) {
  const done = Number(job.progress?.done);
  const total = Number(job.progress?.total);
  if (!total || Number.isNaN(done)) return null;
  return Math.max(0, Math.min(100, Math.round((done / total) * 100)));
}

async function load(next = page.value) {
  loading.value = true;
  message.value = "";
  try {
    const wanted = Math.max(1, next);
    const data = await api<{ items: Job[]; total: number }>(`/api/jobs?page=${wanted}&page_size=${pageSize}`);
    const pages = Math.max(1, Math.ceil(data.total / pageSize));
    if (wanted > pages) {
      page.value = pages;
      await load(pages);
      return;
    }
    jobs.value = data.items;
    total.value = data.total;
    page.value = wanted;
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "加载失败";
  } finally {
    loading.value = false;
  }
}

async function clearRecords() {
  if (busy.value) return;
  if (!window.confirm("清空本机扫描记录和任务列表？网盘上的图书文件会保留。")) return;
  busy.value = true;
  message.value = "";
  try {
    await api("/api/scan/clear", { method: "POST" });
    await load();
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "清空失败";
  } finally {
    busy.value = false;
  }
}

async function command(job: Job, name: string) {
  if (busy.value) return;
  busy.value = true;
  message.value = "";
  try {
    await api(`/api/jobs/${job.id}/${name}`, { method: "POST" });
    await load();
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "操作失败";
  } finally {
    busy.value = false;
  }
}

onMounted(() => {
  load();
});
</script>
