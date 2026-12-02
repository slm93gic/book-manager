<template>
  <section class="page dup-page list-host" :aria-busy="loading">
    <header class="page-head dup-hero">
      <h1>{{ pageTitle }}</h1>
      <p v-if="groupCount" class="dup-stats"><strong>{{ groupCount }}</strong> 组<span></span><strong>{{ bookCount }}</strong> 本</p>
    </header>
    <div class="dup-delete-dock">
      <div class="dup-delete-bar">
        <span class="dup-selected">已选 <strong>{{ picked.size }}</strong> 本</span>
        <button class="danger" :disabled="!picked.size || !!opProgress || loading" @click="removeBooks">
          {{ opProgress ? "删除中…" : "删除所选" }}
        </button>
      </div>
    </div>
    <p v-if="message" class="notice" :class="{ error }">{{ message }}</p>
    <ListLoading :show="loading" />
    <Pager v-if="groupCount" top :page="page" :total="groupCount" :page-size="pageSize" unit="组" :disabled="loading" @change="load" />
    <p v-if="!loading && !groupCount" class="empty">没有重复图书。</p>
    <article v-for="group in groups" :key="group.signature || group.label + pickKey(group.books[0])" class="panel dup-group">
      <div class="dup-head">
        <div class="dup-title">
          <h2>{{ group.label }}</h2>
          <span class="dup-count">{{ group.count }} 本</span>
        </div>
        <div class="dup-actions">
          <span class="dup-picked">已选 {{ groupPicked(group) }} 本</span>
          <button class="danger" :disabled="!groupPicked(group) || !!opProgress || loading" @click="removeGroup(group)">删除所选</button>
          <button class="ghost" :disabled="loading || !!opProgress" @click="ignoreGroup(group)">忽视</button>
        </div>
      </div>
      <div class="dup-cards" :class="{ painting: !!paintSelect }">
        <article
          v-for="book in group.books"
          :key="pickKey(book)"
          class="dup-card"
          :data-pick-key="pickKey(book)"
          :class="{ picked: picked.has(pickKey(book)), pending: !bookHasFormat(book) }"
          @pointerdown="onCardPointerDown($event, pickKey(book))"
        >
          <input type="checkbox" :checked="picked.has(pickKey(book))" @click.stop @change="toggle(book)" />
          <img
            class="cover"
            :class="{ placeholder: hiddenCovers[pickKey(book)] }"
            :src="hiddenCovers[pickKey(book)] ? defaultCover : coverUrl(book.id, bookStore(book))"
            alt=""
            draggable="false"
            loading="lazy"
            @error="coverFallback($event, () => (hiddenCovers[pickKey(book)] = true))"
          />
          <span class="dup-meta">
            <span class="dup-name">
              <button class="book-title" :title="book.title || '未命名'" @click.stop="openDetail(book)">{{ book.title || "未命名" }}</button>
              <span v-if="combined" class="dup-store" :data-store="bookStore(book)">{{ storeLabel(book) }}</span>
              <span v-if="!picked.has(pickKey(book))" class="dup-keep">保留</span>
              <span v-if="isLargest(group, book)" class="dup-max">最大</span>
            </span>
            <span v-if="seriesLabel(book)" class="dup-series">{{ seriesLabel(book) }}</span>
            <span class="card-foot">
              <span class="dup-facts">
                <span class="fact-size">大小 {{ formatSize(book.size) }}</span>
                <span class="fact-format" :class="{ 'pending-format': !bookHasFormat(book) }">格式 {{ bookHasFormat(book) ? formatLabel(bookFormats(book)) : "待删除" }}</span>
                <span class="fact-author" :title="book.authors_text || '—'">作者 {{ book.authors_text || "—" }}</span>
              </span>
              <span class="dup-path" :title="book.relative_path">{{ book.relative_path }}</span>
            </span>
          </span>
        </article>
      </div>
    </article>
    <Pager v-if="groupCount" :page="page" :total="groupCount" :page-size="pageSize" unit="组" :disabled="loading" @change="load" />
    <BookDrawer :book-id="detailId" :store="detailStore" @close="detailId = null" @saved="load" />
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import BookDrawer from "../components/BookDrawer.vue";
import ListLoading from "../components/ListLoading.vue";
import Pager from "../components/Pager.vue";
import { api, ApiError, coverFallback, coverUrl, defaultCover, type Job } from "../api";
import { usePaintSelect } from "../paintSelect";
import { clearProgressCard, setProgressCard, watchToastMessage } from "../toast";

const props = defineProps<{ organized?: boolean; combined?: boolean }>();
const organized = computed(() => !!props.organized);
const combined = computed(() => !!props.combined);
const store = computed(() => (combined.value ? "all" : organized.value ? "shelf" : "library"));
const pageTitle = computed(() =>
  combined.value ? "全部重复" : organized.value ? "已整理重复" : "未分类重复",
);
const groups = ref<{ label: string; count: number; signature?: string; books: DuplicateBook[] }[]>([]);
const groupCount = ref(0);
const bookCount = ref(0);
const page = ref(1);
const pageSize = 100;
const picked = ref(new Set<string>());
const hiddenCovers = reactive<Record<string, boolean>>({});
const detailId = ref<number | null>(null);
const detailStore = ref("library");
const message = ref("");
const error = ref(false);
watchToastMessage(message, error);
const loading = ref(false);
type OpProgress = {
  label: string;
  done: number;
  total: number;
  deleted: number;
  failed: number;
};
const opProgress = ref<OpProgress | null>(null);
const LOCAL_PROGRESS_ID = "dup-op";

function syncLocalProgress(next: OpProgress | null) {
  if (!next) {
    clearProgressCard(LOCAL_PROGRESS_ID);
    return;
  }
  const total = Math.max(1, next.total);
  const done = Math.max(0, Math.min(total, next.done));
  setProgressCard({
    id: LOCAL_PROGRESS_ID,
    title: `${next.label} ${done} / ${total}`,
    detail: `已删除 ${next.deleted} · 失败 ${next.failed}`,
    percent: Math.round((done / total) * 100),
    status: "running",
  });
}

function setDupProgress(next: OpProgress | null) {
  opProgress.value = next;
  syncLocalProgress(next);
}

interface DuplicateBook {
  id: number;
  store?: string;
  title: string;
  authors_text: string;
  primary_format: string;
  formats?: string[];
  size: number;
  relative_path: string;
  series?: string;
  series_index?: string;
}

function bookStore(book: DuplicateBook) {
  if (book.store === "shelf") return "shelf";
  if (book.store === "library") return "library";
  return store.value === "shelf" ? "shelf" : "library";
}

function pickKey(book: DuplicateBook) {
  return `${bookStore(book)}:${book.id}`;
}

function storeLabel(book: DuplicateBook) {
  return bookStore(book) === "shelf" ? "已整理" : "未分类";
}

function openDetail(book: DuplicateBook) {
  detailStore.value = bookStore(book);
  detailId.value = book.id;
}

async function waitDeleteProgress(
  jobId: number,
  totalHint: number,
  base = { done: 0, deleted: 0, failed: 0, total: totalHint },
) {
  const total = Math.max(1, base.total || totalHint);
  setDupProgress({
    label: "删除",
    done: base.done,
    total,
    deleted: base.deleted,
    failed: base.failed,
  });
  while (true) {
    const job = await api<Job>(`/api/jobs/${jobId}`);
    const progress = job.progress || {};
    const jobTotal = Math.max(1, Number(progress.total || totalHint) || 1);
    const jobDone = Math.min(jobTotal, Number(progress.done || 0) || 0);
    setDupProgress({
      label: "删除",
      done: Math.min(total, base.done + jobDone),
      total,
      deleted: base.deleted + (Number(progress.deleted || 0) || 0),
      failed: base.failed + (Number(progress.failed || 0) || 0),
    });
    if (["completed", "failed", "cancelled", "interrupted"].includes(job.status)) return job;
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

function bookFormats(book: DuplicateBook) {
  const listed = (book.formats || []).map((item) => item.replace(/^\./, "").trim().toLowerCase()).filter(Boolean);
  if (listed.length) return listed;
  const fallback = (book.primary_format || "").replace(/^\./, "").trim().toLowerCase();
  return fallback ? [fallback] : [];
}

function bookHasFormat(book: DuplicateBook) {
  return bookFormats(book).length > 0;
}

function formatLabel(value: string | null | undefined | string[]) {
  if (Array.isArray(value)) {
    const labels = value.map((item) => item.replace(/^\./, "").trim().toUpperCase()).filter(Boolean);
    return labels.length ? labels.join(" · ") : "—";
  }
  const text = (value || "").replace(/^\./, "").trim();
  return text ? text.toUpperCase() : "—";
}

function seriesLabel(book: DuplicateBook) {
  const name = (book.series || "").trim();
  const index = (book.series_index || "").trim();
  if (name && index) return `${name} #${index}`;
  if (index) return `#${index}`;
  return name;
}

function formatSize(size: number | null | undefined) {
  if (!size || size <= 0) return "—";
  const mb = size / (1024 * 1024);
  if (mb < 0.01) return "0.01 MB";
  return `${mb.toFixed(2)} MB`;
}

function bySize(a: DuplicateBook, b: DuplicateBook) {
  return (b.size || 0) - (a.size || 0) || pickKey(a).localeCompare(pickKey(b));
}

function isLargest(group: { books: DuplicateBook[] }, book: DuplicateBook) {
  const largest = [...group.books].sort(bySize)[0];
  return largest ? pickKey(largest) === pickKey(book) : false;
}

function bookFormat(book: DuplicateBook) {
  return bookFormats(book)[0] || "";
}

function selectDefaultCopies(list: { books: DuplicateBook[] }[]) {
  const next = new Set<string>();
  for (const group of list) {
    if (group.books.every((book) => !bookHasFormat(book))) {
      for (const book of group.books) next.add(pickKey(book));
      continue;
    }
    const ranked = [...group.books].sort((a, b) => {
      const rank = (book: DuplicateBook) => {
        const format = bookFormat(book);
        if (format === "epub") return 0;
        if (format && format !== "pdf") return 1;
        if (format === "pdf") return 2;
        return 3;
      };
      return rank(a) - rank(b) || bySize(a, b);
    });
    const keep = ranked[0];
    for (const book of group.books) {
      if (!keep || pickKey(book) !== pickKey(keep)) next.add(pickKey(book));
    }
  }
  picked.value = next;
}

function groupPicked(group: { books: DuplicateBook[] }) {
  return group.books.filter((book) => picked.value.has(pickKey(book))).length;
}

function toggle(book: DuplicateBook) {
  const key = pickKey(book);
  const next = new Set(picked.value);
  if (next.has(key)) next.delete(key);
  else next.add(key);
  picked.value = next;
}

function setPickedKey(key: string, on: boolean) {
  const next = new Set(picked.value);
  if (on) next.add(key);
  else next.delete(key);
  picked.value = next;
}

const { paintSelect, onPointerDown: onCardPointerDown } = usePaintSelect<string>({
  cardSelector: ".dup-card",
  dataAttr: "pickKey",
  isBlocked: () => loading.value || !!opProgress.value,
  has: (key) => picked.value.has(key),
  set: setPickedKey,
  parseId: (raw) => raw || null,
});

function splitPicked(books: DuplicateBook[]) {
  const library: number[] = [];
  const shelf: number[] = [];
  for (const book of books) {
    if (!picked.value.has(pickKey(book))) continue;
    if (bookStore(book) === "shelf") shelf.push(book.id);
    else library.push(book.id);
  }
  return { library, shelf };
}

async function deleteByStores(targets: { library: number[]; shelf: number[] }) {
  const total = targets.library.length + targets.shelf.length;
  if (!total) return { message: "", failed: false };
  let done = 0;
  let deleted = 0;
  let failed = 0;
  let last: Job | null = null;
  for (const [selected, ids] of [
    ["library", targets.library],
    ["shelf", targets.shelf],
  ] as const) {
    if (!ids.length) continue;
    const job = await api<{ id: number }>(`/api/books/delete?store=${selected}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: ids }),
    });
    last = await waitDeleteProgress(job.id, ids.length, { done, deleted, failed, total });
    const progress = last.progress || {};
    done += Math.max(ids.length, Number(progress.done || 0) || 0);
    deleted += Number(progress.deleted || 0) || 0;
    failed += Number(progress.failed || 0) || 0;
    if (last.status === "failed") break;
  }
  return {
    message: last?.message || last?.status || "",
    failed: last?.status === "failed" || failed > 0,
  };
}

async function load(next = page.value) {
  loading.value = true;
  error.value = false;
  const wanted = Math.max(1, next);
  try {
    const data = await api<{ groups: typeof groups.value; group_count: number; book_count: number; page: number }>(
      `/api/books/duplicates?store=${store.value}&page=${wanted}&page_size=${pageSize}`,
    );
    const pages = Math.max(1, Math.ceil(data.group_count / pageSize));
    if (wanted > pages) {
      await load(pages);
      return;
    }
    groups.value = data.groups.map((group) => ({
      ...group,
      books: group.books.map((book) => ({
        ...book,
        store: book.store || (store.value === "shelf" ? "shelf" : "library"),
      })).sort(bySize),
    }));
    groupCount.value = data.group_count;
    bookCount.value = data.book_count;
    page.value = data.page || wanted;
    selectDefaultCopies(groups.value);
    groups.value = groups.value.map((group) => ({
      ...group,
      books: [
        ...group.books.filter((book) => !picked.value.has(pickKey(book))),
        ...group.books.filter((book) => picked.value.has(pickKey(book))),
      ],
    }));
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "加载失败";
    error.value = true;
  } finally {
    loading.value = false;
  }
}

async function runBusy(fn: () => Promise<void>) {
  error.value = false;
  try {
    await fn();
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "操作失败";
    error.value = true;
  }
}

async function ignoreGroup(group: { label: string; books: DuplicateBook[] }) {
  await runBusy(async () => {
    const body = combined.value
      ? { books: group.books.map((book) => ({ id: book.id, store: bookStore(book) })) }
      : { book_ids: group.books.map((book) => book.id) };
    await api(`/api/books/duplicates/ignore?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify(body),
    });
    message.value = "已忽视这一组";
    const keys = new Set(group.books.map((book) => pickKey(book)));
    picked.value = new Set([...picked.value].filter((key) => !keys.has(key)));
    await load();
  });
}

async function removeGroup(group: { books: DuplicateBook[] }) {
  const targets = splitPicked(group.books);
  if (!(targets.library.length + targets.shelf.length) || opProgress.value) return;
  await runBusy(async () => {
    try {
      const done = await deleteByStores(targets);
      message.value = done.message;
      error.value = done.failed;
      const keys = new Set(
        group.books.filter((book) => picked.value.has(pickKey(book))).map((book) => pickKey(book)),
      );
      picked.value = new Set([...picked.value].filter((key) => !keys.has(key)));
      await load();
    } finally {
      setDupProgress(null);
    }
  });
}

async function removeBooks() {
  if (!picked.value.size || opProgress.value) return;
  const selected = groups.value.flatMap((group) => group.books).filter((book) => picked.value.has(pickKey(book)));
  const targets = splitPicked(selected);
  if (!(targets.library.length + targets.shelf.length)) return;
  await runBusy(async () => {
    try {
      const done = await deleteByStores(targets);
      message.value = done.message;
      error.value = done.failed;
      picked.value = new Set();
      await load();
    } finally {
      setDupProgress(null);
    }
  });
}

watch([organized, combined], () => {
  picked.value = new Set();
  message.value = "";
  page.value = 1;
  load(1);
});

onMounted(load);
</script>
