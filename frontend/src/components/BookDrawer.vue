<template>
  <transition name="pop">
  <div v-if="open" class="drawer-back" @click.self="!bookLoading && !saving && $emit('close')">
    <aside class="drawer" v-if="bookLoading && !book">
      <div class="detail-head">
        <h2>图书详情</h2>
        <div class="detail-head-actions">
          <button class="ghost" @click="$emit('close')">关闭</button>
        </div>
      </div>
      <p class="page-loading-bar"><span class="btn-spinner dark" aria-hidden="true"></span>加载中…</p>
    </aside>
    <aside class="drawer" v-else-if="!book">
      <div class="detail-head">
        <h2>图书详情</h2>
        <div class="detail-head-actions">
          <button class="ghost" @click="$emit('close')">关闭</button>
        </div>
      </div>
      <p class="notice error">{{ error || "加载失败" }}</p>
    </aside>
    <aside class="drawer" v-else-if="book">
      <div class="detail-head">
        <h2>图书详情</h2>
        <div class="detail-head-actions">
          <button class="ghost" :disabled="aiLoading || saving || bookLoading" @click="aiSuggest">{{ aiLoading ? "AI 补全中…" : "AI 补全" }}</button>
          <button class="ghost" :disabled="saving || bookLoading" @click="$emit('close')">关闭</button>
        </div>
      </div>
      <div class="detail-body">
        <div class="detail-side">
          <img
            class="cover lg"
            :class="{ placeholder: !showCover }"
            :src="showCover ? coverUrl(book.id, store || 'library') : defaultCover"
            alt=""
            @error="hideCover"
          />
          <p class="muted">来源 {{ book.metadata_source || "未知" }} · 可信度 {{ book.confidence || "未知" }} · {{ formatList }}</p>
        </div>
        <div class="detail-form">
          <div v-if="aiBefore" class="ai-inline-bar">
            <p class="muted">{{ aiModel ? `已用 ${aiModel} 填入建议` : "已填入 AI 建议" }}；有变化的字段下方显示原值，可单项或全部改回</p>
            <div class="ai-inline-actions">
              <button type="button" class="ghost" @click="restoreAllAiBefore">全部改回原值</button>
              <button type="button" class="ghost" @click="dismissAiBefore">收起原值</button>
            </div>
          </div>
          <div class="field">
            <span class="field-name">书名<label class="check"><input type="checkbox" v-model="form.lock_title" />锁定</label></span>
            <input v-model="form.title" />
            <p v-if="aiOld('title')" class="ai-old">
              <span>原值 {{ displayAiValue(aiOld('title')!) }}</span>
              <button type="button" class="ghost" @click="restoreAiField('title')">改回</button>
            </p>
          </div>
          <div class="field">
            <span class="field-name">文件名<span class="field-hint">不含扩展名；保存时只改主格式文件名，不改文件夹</span></span>
            <input v-model="form.filename" />
            <p v-if="aiOld('filename')" class="ai-old">
              <span>原值 {{ displayAiValue(aiOld('filename')!) }}</span>
              <button type="button" class="ghost" @click="restoreAiField('filename')">改回</button>
            </p>
          </div>
          <div class="detail-row">
            <div class="field">
              <span class="field-name">作者<label class="check"><input type="checkbox" v-model="form.lock_authors" />锁定</label></span>
              <input v-model="authors" placeholder="用顿号或逗号分隔" />
              <p v-if="aiOld('authors')" class="ai-old">
                <span>原值 {{ displayAiValue(aiOld('authors')!) }}</span>
                <button type="button" class="ghost" @click="restoreAiField('authors')">改回</button>
              </p>
            </div>
            <div class="field">
              <span class="field-name">标签<label class="check"><input type="checkbox" v-model="form.lock_tags" />锁定</label></span>
              <input v-model="tags" placeholder="用顿号或逗号分隔" />
              <p v-if="aiOld('tags')" class="ai-old">
                <span>原值 {{ displayAiValue(aiOld('tags')!) }}</span>
                <button type="button" class="ghost" @click="restoreAiField('tags')">改回</button>
              </p>
            </div>
          </div>
          <p v-if="store !== 'shelf' && book.suggested_category" class="muted detail-note">推荐分类 {{ book.suggested_category }}。按中国图书馆分类法，用这本书自己的书名和标签算出，不写回文件。</p>
          <div class="detail-pair">
            <div class="field">
              <span class="field-name">丛书<label class="check"><input type="checkbox" v-model="form.lock_series" />锁定</label></span>
              <input v-model="form.series" />
              <p v-if="aiOld('series')" class="ai-old">
                <span>原值 {{ displayAiValue(aiOld('series')!) }}</span>
                <button type="button" class="ghost" @click="restoreAiField('series')">改回</button>
              </p>
            </div>
            <div class="field">
              <span class="field-name">序号</span>
              <input v-model="form.series_index" />
              <p v-if="aiOld('series_index')" class="ai-old">
                <span>原值 {{ displayAiValue(aiOld('series_index')!) }}</span>
                <button type="button" class="ghost" @click="restoreAiField('series_index')">改回</button>
              </p>
            </div>
          </div>
          <div class="detail-pair">
            <div class="field">
              <span class="field-name">出版社</span>
              <input v-model="form.publisher" />
              <p v-if="aiOld('publisher')" class="ai-old">
                <span>原值 {{ displayAiValue(aiOld('publisher')!) }}</span>
                <button type="button" class="ghost" @click="restoreAiField('publisher')">改回</button>
              </p>
            </div>
            <div class="field">
              <span class="field-name">ISBN</span>
              <input v-model="form.isbn" />
              <p v-if="aiOld('isbn')" class="ai-old">
                <span>原值 {{ displayAiValue(aiOld('isbn')!) }}</span>
                <button type="button" class="ghost" @click="restoreAiField('isbn')">改回</button>
              </p>
            </div>
          </div>
          <div class="field">
            <span class="field-name">简介</span>
            <textarea v-model="form.description" rows="6" />
            <p v-if="aiOld('description')" class="ai-old">
              <span>原值 {{ displayAiValue(aiOld('description')!) }}</span>
              <button type="button" class="ghost" @click="restoreAiField('description')">改回</button>
            </p>
          </div>
          <p class="muted detail-note">保存时把改过的书名、作者、标签、丛书、出版社、ISBN、简介写回主格式文件，并可改主格式文件名；不改文件夹与章节正文。</p>
          <p v-if="error" class="notice error">{{ error }}</p>
          <p v-if="notice" class="notice">{{ notice }}</p>
          <button class="primary" :disabled="saving || aiLoading" @click="save">
            <span v-if="saving" class="btn-spinner" aria-hidden="true"></span>
            {{ saving ? "保存中…" : "保存并锁定已改字段" }}
          </button>
        </div>
      </div>
      <div class="detail-files">
        <h3>文件</h3>
        <ul>
          <li v-for="file in book.files" :key="file.relative_path">{{ file.relative_path }}</li>
        </ul>
      </div>
    </aside>
  </div>
  </transition>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { api, ApiError, coverUrl, defaultCover } from "../api";

const props = defineProps<{ bookId: number | null; store?: string }>();
const emit = defineEmits<{ close: []; saved: [] }>();
const open = ref(false);
const book = ref<any>(null);
const formatList = computed(() => {
  const formats = (book.value?.formats || [])
    .map((item: string) => String(item || "").replace(/^\./, "").trim().toUpperCase())
    .filter(Boolean);
  if (formats.length) return formats.join(" · ");
  const fallback = String(book.value?.primary_format || "").replace(/^\./, "").trim().toUpperCase();
  return fallback || "未知格式";
});
const authors = ref("");
const tags = ref("");
const error = ref("");
const notice = ref("");
const showCover = ref(true);
const aiLoading = ref(false);
const saving = ref(false);
const bookLoading = ref(false);
const originalFilename = ref("");
const aiModel = ref("");
type AiFieldKey = "title" | "filename" | "authors" | "tags" | "series" | "series_index" | "publisher" | "isbn" | "description";
type AiBefore = Record<AiFieldKey, string>;
const aiBefore = ref<AiBefore | null>(null);
const form = reactive({
  title: "",
  filename: "",
  series: "",
  series_index: "",
  publisher: "",
  isbn: "",
  description: "",
  lock_title: false,
  lock_authors: false,
  lock_tags: false,
  lock_series: false,
});

function primaryFilename(item: any) {
  const files = item?.files || [];
  const primary = files.find((file: any) => file.is_primary) || files[0];
  const path = primary?.relative_path || item?.relative_path || "";
  const name = String(path).split("/").pop() || "";
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot) : name;
}

function fillForm(item: any) {
  form.title = item.title || "";
  form.filename = primaryFilename(item);
  originalFilename.value = form.filename;
  form.series = item.series || "";
  form.series_index = item.series_index || "";
  form.publisher = item.publisher || "";
  form.isbn = item.isbn || "";
  form.description = item.description || "";
  form.lock_title = !!item.lock_title;
  form.lock_authors = !!item.lock_authors;
  form.lock_tags = !!item.lock_tags;
  form.lock_series = !!item.lock_series;
  authors.value = item.authors_text || (item.authors || []).join("、");
  tags.value = item.tags_text || (item.tags || []).join("、");
  dismissAiBefore();
}

watch(
  () => props.bookId,
  async (id) => {
    open.value = id != null;
    showCover.value = true;
    error.value = "";
    notice.value = "";
    saving.value = false;
    dismissAiBefore();
    if (!id) {
      book.value = null;
      bookLoading.value = false;
      return;
    }
    bookLoading.value = true;
    book.value = null;
    try {
      book.value = await api(`/api/books/${id}?store=${props.store || "library"}`);
      fillForm(book.value);
    } catch (err) {
      error.value = err instanceof ApiError ? err.message : "加载失败";
    } finally {
      bookLoading.value = false;
    }
  },
);

function hideCover() {
  if (showCover.value) showCover.value = false;
}

function split(value: string) {
  return value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean);
}

function normalizeCompare(value: string) {
  return String(value || "").replace(/\s+/g, " ").trim();
}

function displayAiValue(value: string) {
  const text = String(value || "").trim();
  return text || "（空）";
}

function snapshotBefore(): AiBefore {
  return {
    title: form.title,
    filename: form.filename,
    authors: authors.value,
    tags: tags.value,
    series: form.series,
    series_index: form.series_index,
    publisher: form.publisher,
    isbn: form.isbn,
    description: form.description,
  };
}

function aiOld(key: AiFieldKey) {
  const before = aiBefore.value;
  if (!before) return "";
  const current =
    key === "authors" ? authors.value : key === "tags" ? tags.value : String(form[key as keyof typeof form] ?? "");
  if (normalizeCompare(before[key]) === normalizeCompare(current)) return "";
  return before[key];
}

function dismissAiBefore() {
  aiBefore.value = null;
  aiModel.value = "";
}

function restoreAiField(key: AiFieldKey) {
  const before = aiBefore.value;
  if (!before) return;
  if (key === "title") {
    form.title = before.title;
    form.lock_title = false;
  } else if (key === "filename") {
    form.filename = before.filename;
  } else if (key === "authors") {
    authors.value = before.authors;
    form.lock_authors = false;
  } else if (key === "tags") {
    tags.value = before.tags;
    form.lock_tags = false;
  } else if (key === "series") {
    form.series = before.series;
    form.lock_series = false;
  } else if (key === "series_index") {
    form.series_index = before.series_index;
  } else if (key === "publisher") {
    form.publisher = before.publisher;
  } else if (key === "isbn") {
    form.isbn = before.isbn;
  } else if (key === "description") {
    form.description = before.description;
  }
}

function restoreAllAiBefore() {
  if (!aiBefore.value) return;
  for (const key of Object.keys(aiBefore.value) as AiFieldKey[]) restoreAiField(key);
  notice.value = "已全部改回原值";
}

async function aiSuggest() {
  if (!props.bookId) return;
  error.value = "";
  notice.value = "";
  aiLoading.value = true;
  try {
    const data = await api<{
      title: string;
      authors: string[];
      tags: string[];
      series: string;
      series_index: string;
      publisher: string;
      isbn: string;
      description: string;
      filename: string;
      model?: string;
    }>(`/api/books/${props.bookId}/ai-suggest?store=${props.store || "library"}`, { method: "POST" });
    const before = snapshotBefore();
    const nextTitle = data.title || form.title;
    const nextAuthors = (data.authors || []).join("、");
    const nextTags = (data.tags || []).join("、");
    const nextFilename = data.filename || form.filename;
    form.title = nextTitle;
    form.lock_title = true;
    authors.value = nextAuthors;
    form.lock_authors = true;
    tags.value = nextTags;
    form.lock_tags = true;
    form.series = data.series || "";
    form.series_index = data.series_index || "";
    form.lock_series = true;
    form.publisher = data.publisher || "";
    form.isbn = data.isbn || "";
    form.description = data.description || "";
    form.filename = nextFilename;
    aiModel.value = data.model || "";
    aiBefore.value = before;
    notice.value = data.model ? `已用 ${data.model} 填入建议，原值在对应输入框下方` : "已填入 AI 建议，原值在对应输入框下方";
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : "AI 补全失败";
  } finally {
    aiLoading.value = false;
  }
}

async function save() {
  if (!props.bookId || !book.value || saving.value) return;
  error.value = "";
  notice.value = "";
  saving.value = true;
  const authorText = book.value.authors_text || (book.value.authors || []).join("、");
  const tagText = book.value.tags_text || (book.value.tags || []).join("、");
  if (form.title !== (book.value.title || "")) form.lock_title = true;
  if (authors.value !== authorText) form.lock_authors = true;
  if (tags.value !== tagText) form.lock_tags = true;
  if (form.series !== (book.value.series || "") || form.series_index !== (book.value.series_index || "")) {
    form.lock_series = true;
  }
  const body: Record<string, unknown> = {
    title: form.title,
    authors: split(authors.value),
    tags: split(tags.value),
    series: form.series,
    series_index: form.series_index,
    publisher: form.publisher,
    isbn: form.isbn,
    description: form.description,
    lock_title: form.lock_title,
    lock_authors: form.lock_authors,
    lock_tags: form.lock_tags,
    lock_series: form.lock_series,
  };
  if (form.filename.trim() && form.filename.trim() !== originalFilename.value) {
    body.filename = form.filename.trim();
  }
  try {
    const saved = await api<{ meta_error?: string; opf_error?: string; file_rename_error?: string; file_renamed?: boolean }>(
      `/api/books/${props.bookId}?store=${props.store || "library"}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    );
    const metaError = saved?.meta_error || saved?.opf_error;
    if (metaError || saved?.file_rename_error) {
      error.value = [metaError && `回写源数据失败：${metaError}`, saved?.file_rename_error && `改文件名失败：${saved.file_rename_error}`]
        .filter(Boolean)
        .join("；");
      emit("saved");
      return;
    }
    emit("saved");
    emit("close");
  } catch (err) {
    error.value = err instanceof ApiError ? err.message : "保存失败";
  } finally {
    saving.value = false;
  }
}
</script>
