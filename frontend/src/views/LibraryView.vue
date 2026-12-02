<template>
  <section class="page" :class="{ focused: unclassified || organized }">
    <div class="browse-top" :class="{ sticky: unclassified || organized }">
      <header class="page-head">
        <h1>{{ pageTitle }}</h1>
      </header>
      <div class="toolbar" :class="{ compact: unclassified || organized }">
        <div class="toolbar-search">
          <input class="search" v-model="q" :placeholder="searchPlaceholder" :disabled="blocked" @keyup.enter="load(1)" />
          <select v-model="sort" aria-label="排序" :disabled="blocked" @change="changeSort">
            <option value="name">文件名</option>
            <option value="title">书名</option>
            <option value="author">作者</option>
            <option value="size">大小</option>
            <option value="format">格式</option>
            <option value="path">路径</option>
            <option value="mtime">修改时间</option>
            <option value="series">丛书</option>
          </select>
          <template v-if="!(unclassified || organized)">
            <label class="check"><input type="checkbox" v-model="recursive" :disabled="blocked" /> 包含子目录</label>
            <button class="ghost" :disabled="blocked" @click="load(1)">{{ listLoading ? "查询中…" : "查询" }}</button>
          </template>
        </div>
        <div v-if="!(unclassified || organized)" class="toolbar-actions">
          <button class="ghost" :disabled="blocked" @click="askFolder">{{ categoryShare ? `在 ${categoryShare} 下新建分类` : "在书库下新建分类" }}</button>
          <button class="ghost" :disabled="blocked || !selectedFolder" @click="renameFolder">重命名</button>
          <button class="ghost" :disabled="blocked || !selectedFolder" @click="markClassified">标为已分类</button>
          <button class="danger" :disabled="blocked || !selectedFolder" @click="removeFolder">删除空目录</button>
          <span class="spacer"></span>
          <button class="primary" :disabled="blocked || !picked.size" @click="askMove">移动到…{{ picked.size ? `（${picked.size}）` : "" }}</button>
          <button class="danger" :disabled="blocked || !picked.size" @click="removeBooks">删除所选</button>
          <button class="danger" :disabled="!picked.size || !!opProgress" @click="renamePicked">移除《》</button>
          <button class="ghost" :disabled="blocked" @click="scan">{{ scanLabel }}</button>
          <button class="danger" :disabled="blocked" @click="clearRecords">清空扫描记录</button>
        </div>
        <div v-else class="toolbar-actions">
          <button class="primary" :disabled="blocked || !picked.size" @click="askMove">移动到…{{ picked.size ? `（${picked.size}）` : "" }}</button>
          <button class="ghost" :disabled="blocked || !picked.size || !!opProgress" @click="askReplace">字符替换</button>
          <button class="ghost" :disabled="!picked.size || !!opProgress" @click="renamePicked">移除《》</button>
          <button class="ghost" :disabled="blocked || !picked.size || !!opProgress" @click="aiFixPicked">AI修正</button>
          <button class="danger" :disabled="blocked || !picked.size" @click="removeBooks">删除所选</button>
          <button
            v-if="organized || unclassified"
            type="button"
            class="ghost tree-bulk-eye"
            :class="{ off: organized ? allFoldersHidden : allTitleInitialsHidden }"
            :title="(organized ? allFoldersHidden : allTitleInitialsHidden) ? '一键显示全部目录图书' : '一键隐藏全部目录图书'"
            @click="organized ? toggleAllFolderVisibility() : toggleAllTitleInitialVisibility()"
          >{{ (organized ? allFoldersHidden : allTitleInitialsHidden) ? "🙈" : "👁" }}</button>
          <span class="muted picked-count">已选 {{ picked.size }} / {{ total }} 本</span>
          <details ref="moreBox" class="more">
            <summary class="ghost" :aria-disabled="blocked">更多</summary>
            <div class="more-menu">
              <button class="ghost" :disabled="blocked" @click="runMore(() => load(1))">{{ listLoading ? "查询中…" : "查询" }}</button>
              <button class="ghost" :disabled="blocked || !selectedFolder" @click="runMore(renameFolder)">重命名</button>
              <button class="danger" :disabled="blocked || !selectedFolder" @click="runMore(removeFolder)">清除空文件夹</button>
              <button class="ghost" :disabled="blocked" @click="runMore(scan)">{{ scanLabel }}</button>
              <button class="danger" :disabled="blocked" @click="runMore(clearRecords)">清空扫描记录</button>
            </div>
          </details>
        </div>
      </div>
    </div>
    <p v-if="message" class="notice" :class="{ error }">{{ message }}</p>
    <div class="split" :class="{ solo: !unclassified && !organized }">
      <SuggestTree
        v-if="unclassified"
        initial-index
        heading="目录"
        empty-text="还没有可分组的图书。"
        store="library"
        :items="suggestions"
        :selected="suggest"
        @select="chooseSuggest"
        @visibility="onTitleInitialVisibility"
      />
      <FolderTree v-else :key="route.path" ref="tree" :store="store" :selected-id="selectedFolder?.id ?? null" @select="choose" @drop-books="onDrop" @visibility="onFolderVisibility" />
      <div class="panel list" :aria-busy="listLoading || busy">
        <ListLoading :show="listLoading" />
        <div v-if="unclassified || organized" class="dir-filter">
          <button type="button" class="dir-trigger" :disabled="blocked" @click="toggleDir">
            <span>{{ dirLabel }}</span>
            <span class="dir-caret">▾</span>
          </button>
          <template v-if="dirOpen">
            <div class="dir-back" @click="dirOpen = false"></div>
            <div class="dir-panel">
              <input ref="dirSearch" v-model="dirQuery" :placeholder="unclassified ? '搜索首字母目录' : '搜索目录'" />
              <div class="dir-options">
                <button type="button" :class="{ on: dirIsAll }" @click="pickDirAll">{{ unclassified ? "全部" : dirRootName }}</button>
                <div
                  v-for="item in filteredDirs"
                  :key="item.key"
                  class="dir-option-row"
                  :class="{ on: item.on, dimmed: !!(item.folder?.books_hidden || item.books_hidden) }"
                >
                  <button type="button" class="dir-option" :class="{ on: item.on }" @click="pickDir(item)">{{ item.label }}</button>
                  <button
                    v-if="organized && item.folder"
                    type="button"
                    class="tree-eye"
                    :class="{ off: !!item.folder.books_hidden }"
                    :title="item.folder.books_hidden ? '显示该目录图书' : '隐藏该目录图书'"
                    @click.stop="toggleFolderVisibility(item.folder)"
                  >{{ item.folder.books_hidden ? "🙈" : "👁" }}</button>
                  <button
                    v-else-if="unclassified && item.suggest"
                    type="button"
                    class="tree-eye"
                    :class="{ off: !!item.books_hidden }"
                    :title="item.books_hidden ? '显示该目录图书' : '隐藏该目录图书'"
                    @click.stop="toggleTitleInitialVisibility(item.suggest)"
                  >{{ item.books_hidden ? "🙈" : "👁" }}</button>
                </div>
                <p v-if="!filteredDirs.length" class="muted">没有匹配的{{ unclassified ? "首字母目录" : "目录" }}</p>
              </div>
            </div>
          </template>
        </div>
        <div v-if="(listingQuery || listingSuggest) && books.length >= total" class="pager top">
          <span class="page-total">共 {{ total }} 本</span>
          <div class="pager-actions">
            <button class="ghost" type="button" @click="scrollPageBottom">底部</button>
          </div>
        </div>
        <Pager v-else top :page="page" :total="total" :page-size="pageSize" unit="本" :disabled="blocked" @change="load" />
        <div v-if="!(unclassified || organized)" class="row list-tools">
          <span class="muted">已选 {{ picked.size }} / {{ total }} 本</span>
          <button class="ghost" :disabled="blocked || !books.length" @click="selectPage">全选本页</button>
          <button class="ghost" :disabled="blocked || !total" @click="selectResults">全选当前结果</button>
          <button class="ghost" :disabled="blocked || !picked.size" @click="clearPicked">取消选择</button>
          <button class="ghost" :disabled="blocked || !picked.size" @click="askTags">修改标签</button>
          <button class="ghost" :disabled="blocked || !picked.size" @click="writeTags">回写标签</button>
        </div>
        <template v-if="unclassified || organized">
          <div class="lib-select">
            <label class="check"><input ref="pageBox" type="checkbox" title="全选本页" :checked="pageChecked" @change="togglePage" /> 全选本页</label>
          </div>
          <div class="lib-cards poster-cards" :class="{ painting: !!paintSelect }">
            <article
              v-for="book in books"
              :key="book.id"
              class="poster-card"
              :data-book-id="book.id"
              :class="{ picked: picked.has(book.id), conflict: book.name_conflict, pending: !bookHasFormat(book) }"
              draggable="true"
              @pointerdown="onPosterPointerDown($event, book.id)"
              @dragstart="onPosterDragStart($event, book.id)"
            >
              <span class="poster-cover">
                <input type="checkbox" :checked="picked.has(book.id)" @click.stop @change="toggle(book.id)" />
                <img
                  class="cover"
                  :class="{ placeholder: hiddenCovers[book.id] }"
                  :src="hiddenCovers[book.id] ? defaultCover : coverUrl(book.id, store)"
                  alt=""
                  draggable="false"
                  loading="lazy"
                  @error="coverFallback($event, () => (hiddenCovers[book.id] = true))"
                />
                <span class="poster-detail">
                  <span class="fact-size">大小 {{ formatSize(book.size) }}</span>
                  <span class="fact-format" :class="{ 'pending-format': !bookHasFormat(book) }">格式 {{ bookHasFormat(book) ? formatLabel(bookFormats(book)) : "待删除" }}</span>
                  <span class="fact-author">作者 {{ book.authors_text || "—" }}</span>
                  <span v-if="book.series" class="poster-series">{{ book.series }} #{{ book.series_index }}</span>
                  <span v-if="book.suggested_category" class="poster-suggest">推荐 {{ book.suggested_category }}</span>
                  <span class="poster-path">{{ book.relative_path }}</span>
                </span>
              </span>
              <span class="poster-name">
                <button class="book-title" :class="{ bad: book.title_issue === 'brackets' }" :title="book.title || '未命名'" @click.stop="detailId = book.id">{{ book.title || "未命名" }}</button>
                <span v-if="book.name_conflict" class="mark">同名</span>
                <button v-if="book.title_issue === 'brackets'" type="button" class="rename-one" :disabled="renaming.has(book.id)" :title="`改为「${book.title_suggestion}」`" @click.stop="renameMarked([book])">重命名</button>
                <button v-if="stripLeadingNumber(book.title)" type="button" class="rename-one" :disabled="renaming.has(book.id)" :title="`改为「${stripLeadingNumber(book.title)}」`" @click.stop="stripNumberTitle(book)">去数字</button>
              </span>
            </article>
          </div>
        </template>
        <table v-else class="books">
          <colgroup>
            <col class="col-check" />
            <col class="col-cover" />
            <col class="col-title" />
            <col class="col-author" />
            <col class="col-size" />
            <col class="col-format" />
            <col class="col-path" />
          </colgroup>
          <thead>
            <tr>
              <th><input ref="pageBox" type="checkbox" title="全选本页" :checked="pageChecked" @change="togglePage" /></th>
              <th>封面</th>
              <th><button type="button" class="sort-head" :class="{ on: sort === 'title' }" @click="toggleSort('title')">书名{{ mark('title') }}</button></th>
              <th><button type="button" class="sort-head" :class="{ on: sort === 'author' }" @click="toggleSort('author')">作者{{ mark('author') }}</button></th>
              <th><button type="button" class="sort-head" :class="{ on: sort === 'size' }" @click="toggleSort('size')">大小{{ mark('size') }}</button></th>
              <th><button type="button" class="sort-head" :class="{ on: sort === 'format' }" @click="toggleSort('format')">格式{{ mark('format') }}</button></th>
              <th><button type="button" class="sort-head" :class="{ on: sort === 'path' }" @click="toggleSort('path')">路径{{ mark('path') }}</button></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="book in books" :key="book.id" class="book-row" :class="{ conflict: book.name_conflict, 'bad-title': book.title_issue === 'brackets' }" draggable="true" @dragstart="drag($event, book.id)">
              <td><input type="checkbox" :checked="picked.has(book.id)" @change="toggle(book.id)" /></td>
              <td class="cover-cell">
                <img
                  class="cover"
                  :class="{ placeholder: hiddenCovers[book.id] }"
                  :src="hiddenCovers[book.id] ? defaultCover : coverUrl(book.id, store)"
                  alt=""
                  loading="lazy"
                  @error="coverFallback($event, () => (hiddenCovers[book.id] = true))"
                />
              </td>
              <td>
                <button class="book-title" :class="{ bad: book.title_issue === 'brackets' }" @click="detailId = book.id">{{ book.title || "未命名" }}</button>
                <span v-if="book.name_conflict" class="mark">同名</span>
                <button v-if="book.title_issue === 'brackets'" type="button" class="rename-one" :disabled="renaming.has(book.id)" :title="`改为「${book.title_suggestion}」`" @click="renameMarked([book])">重命名</button>
                <div class="muted" v-if="book.series">{{ book.series }} #{{ book.series_index }}</div>
              </td>
              <td class="clip">{{ book.authors_text || "—" }}</td>
              <td class="clip">{{ formatSize(book.size) }}</td>
              <td class="clip">{{ formatLabel(bookFormats(book)) }}</td>
              <td class="path">{{ book.relative_path }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!books.length" class="empty">这个范围里没有图书。</p>
        <div v-if="(listingQuery || listingSuggest) && books.length >= total" class="pager">
          <span class="page-total">共 {{ total }} 本</span>
          <div class="pager-actions">
            <button class="ghost" type="button" @click="scrollPageTop">顶部</button>
          </div>
        </div>
        <Pager v-else :page="page" :total="total" :page-size="pageSize" unit="本" :disabled="blocked" @change="load" />
      </div>
    </div>
    <BookDrawer :book-id="detailId" :store="store" @close="detailId = null" @saved="load(page)" />
    <transition name="pop">
    <div v-if="dialog" class="modal-back" @click.self="dialog = ''">
      <div class="modal">
        <h2>{{ dialogTitle }}</h2>
        <p v-if="dialog === 'move'">把选中的 {{ moveIds.length }} 本图书从书库手动移到 {{ categoryShare || "书库" }} 下，例如 {{ categoryShare || "书库" }}/小说。</p>
        <p v-else-if="dialog === 'tags'" class="muted">只改选中图书的标签，并写回各自主格式文件。同书其他格式、未选中的图书都不改。</p>
        <p v-else-if="dialog === 'replace'" class="muted">把选中的 {{ picked.size }} 本里，书名或作者中的文字换成新的，并写回各自主格式文件。同书其他格式、未选中的图书都不改。</p>
        <p v-else class="muted">分类文件夹建在 {{ categoryShare || "书库" }} 下，不会建到某一本书里面。</p>
        <template v-if="dialog === 'tags'">
          <label class="field">方式
            <select v-model="tagMode">
              <option value="add">添加标签</option>
              <option value="remove">移除标签</option>
              <option value="replace">替换为这些标签</option>
            </select>
          </label>
          <label class="field">标签<input v-model="tagInput" placeholder="多个标签用顿号或逗号分隔，例如 小说、历史" /></label>
        </template>
        <template v-else-if="dialog === 'replace'">
          <div class="replace-fields" role="radiogroup" aria-label="替换属性">
            <label class="check"><input type="radio" value="title" v-model="replaceField" /> 书名</label>
            <label class="check"><input type="radio" value="author" v-model="replaceField" /> 作者</label>
          </div>
          <p class="muted">下面是已勾选图书的{{ replaceFieldLabel }}。单击选中并填入查找框，可多选。</p>
          <div class="replace-choices">
            <button
              v-for="item in replaceChoices"
              :key="item"
              type="button"
              :class="{ on: replaceTerms.includes(item) }"
              @click="toggleReplaceChoice(item)"
            >{{ item }}</button>
            <p v-if="!replaceChoices.length" class="muted">选中的图书没有{{ replaceFieldLabel }}。</p>
          </div>
          <label class="field">查找<textarea v-model="replaceFind" class="replace-find" rows="3" placeholder="点上面的内容填入，一行一项，也可自己输入" /></label>
          <label class="field">替换为<input v-model="replaceWith" placeholder="留空则删掉这段文字" /></label>
          <ul v-if="replacePreview.length" class="replace-preview">
            <li v-for="item in replacePreview" :key="item.id">{{ item.before }} → {{ item.after || `（${replaceFieldLabel}会变成空，这一本不会改）` }}</li>
          </ul>
          <p v-else-if="replaceTerms.length" class="muted">选中的{{ replaceFieldLabel }}里没有这些文字。其他页里如果有，确认后也会替换。</p>
        </template>
        <template v-else-if="dialog === 'move'">
          <div v-if="recentCategories.length" class="recent-categories">
            <p class="muted">最近常用</p>
            <div class="recent-category-row">
              <button
                v-for="folder in recentCategories"
                :key="folder.id"
                type="button"
                class="category-card author-tag"
                :class="{ on: dialogValue === folder.relative_path && !newCategory.trim() }"
                :style="{ background: categoryFill(folder.relative_path) }"
                :title="folder.name"
                @click="chooseCategory(folder.relative_path)"
              >
                <span>{{ folder.name }}</span>
              </button>
            </div>
          </div>
          <label class="field">已有分类
            <button type="button" class="category-trigger" @click="openCategoryPanel">
              {{ chosenCategoryName && !newCategory.trim() ? chosenCategoryName : "请选择" }}
            </button>
          </label>
          <label class="field">或在 {{ categoryShare || "书库" }} 下新建并移入<input v-model="newCategory" placeholder="例如 小说" /></label>
          <p v-if="newCategory.trim()" class="muted">将新建「{{ newCategory.trim() }}」并移入。</p>
        </template>
        <input v-else v-model="dialogValue" placeholder="分类名称，例如 小说" />
        <p v-if="dialog === 'move' && moveIds.length > threshold">数量超过 {{ threshold }}，确认后才会移动。</p>
        <div class="row" style="margin-top: 12px">
          <button class="primary" :disabled="busy" @click="confirmDialog">
            <span v-if="busy" class="btn-spinner" aria-hidden="true"></span>
            {{ busy ? "处理中…" : "确定" }}
          </button>
          <button class="ghost" :disabled="busy" @click="dialog = ''">取消</button>
        </div>
      </div>
    </div>
    </transition>
    <transition name="pop">
    <div v-if="categoryPanel" class="modal-back category-panel-back" @click.self="categoryPanel = false">
      <div class="modal category-panel">
        <h2>选择分类</h2>
        <label class="field">
          <input v-model="categoryQuery" placeholder="搜索分类，例如 小说" />
          <span class="muted">{{ categoryHint }}</span>
        </label>
        <div ref="categoryList" class="category-board" role="listbox">
          <section v-if="categoryLayout.authors.length" class="category-authors">
            <h3>作者<span>{{ categoryLayout.authors.length }}</span></h3>
            <div class="category-author-grid">
              <button
                v-for="folder in categoryLayout.authors"
                :key="folder.id"
                type="button"
                class="category-card author-tag"
                :class="{ on: dialogValue === folder.relative_path }"
                :style="{ background: categoryFill(folder.relative_path) }"
                :data-path="folder.relative_path"
                :title="folder.name"
                role="option"
                :aria-selected="dialogValue === folder.relative_path"
                @click="chooseCategory(folder.relative_path)"
              >
                <span>{{ folder.suffix }}</span>
              </button>
            </div>
          </section>
          <div v-if="categoryLayout.loose.length" class="category-loose">
            <button
              v-for="folder in categoryLayout.loose"
              :key="folder.id"
              type="button"
              class="category-card"
              :class="{ on: dialogValue === folder.relative_path }"
              :style="{ background: categoryFill(folder.relative_path) }"
              :data-path="folder.relative_path"
              :title="folder.name"
              role="option"
              :aria-selected="dialogValue === folder.relative_path"
              @click="chooseCategory(folder.relative_path)"
            >
              <span>{{ folder.name }}</span>
            </button>
          </div>
          <section v-for="group in categoryLayout.groups" :key="group.key" class="category-authors">
            <h3>{{ group.key }}<span>{{ group.items.length }}</span></h3>
            <div class="category-author-grid">
              <button
                v-for="folder in group.items"
                :key="folder.id"
                type="button"
                class="category-card author-tag"
                :class="{ on: dialogValue === folder.relative_path }"
                :style="{ background: categoryFill(folder.relative_path) }"
                :data-path="folder.relative_path"
                :title="folder.name"
                role="option"
                :aria-selected="dialogValue === folder.relative_path"
                @click="chooseCategory(folder.relative_path)"
              >
                <span>{{ folder.suffix }}</span>
              </button>
            </div>
          </section>
          <p v-if="!categoryLayout.authors.length && !categoryLayout.loose.length && !categoryLayout.groups.length" class="muted">没有匹配的分类</p>
        </div>
        <div class="row" style="margin-top: 12px">
          <button class="ghost" type="button" @click="categoryPanel = false">关闭</button>
        </div>
      </div>
    </div>
    </transition>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";
import BookDrawer from "../components/BookDrawer.vue";
import FolderTree from "../components/FolderTree.vue";
import ListLoading from "../components/ListLoading.vue";
import Pager from "../components/Pager.vue";
import SuggestTree from "../components/SuggestTree.vue";
import { api, ApiError, coverFallback, coverUrl, defaultCover, waitJob, type BookRow, type FolderNode, type Job } from "../api";
import { usePaintSelect } from "../paintSelect";
import { scrollPageBottom, scrollPageTop } from "../scroll";
import { clearProgressCard, pushToast, setProgressCard, watchToastMessage } from "../toast";

const props = defineProps<{ unclassified?: boolean; organized?: boolean }>();
const route = useRoute();
const unclassified = ref(!!props.unclassified || route.path === "/unclassified");
const organized = ref(!!props.organized || route.path === "/classified");
const pageTitle = computed(() => (organized.value ? "已整理" : unclassified.value ? "未分类" : "书库"));
const searchPlaceholder = computed(() =>
  unclassified.value ? "搜索书名、作者、标签、路径" : "搜索书名、作者、标签、路径",
);
const store = computed(() => (organized.value ? "shelf" : "library"));
const scanLabel = computed(() => (organized.value ? "扫描已整理" : "扫描未分类"));
const books = ref<BookRow[]>([]);
const hiddenCovers = reactive<Record<number, boolean>>({});
const total = ref(0);
const page = ref(1);
const pageSize = 1000;
const listingQuery = ref("");
const listingSuggest = ref("");
const q = ref("");
const suggest = ref("");
const suggestions = ref<{ name: string; count: number; books_hidden?: number }[]>([]);
const allTitleInitialsHidden = computed(
  () => suggestions.value.length > 0 && suggestions.value.every((item) => !!Number(item.books_hidden || 0)),
);
const sort = ref("title");
const order = ref("asc");
const recursive = ref(false);
const selectedFolder = ref<FolderNode | null>(null);
const dirOpen = ref(false);
const dirQuery = ref("");
const dirSearch = ref<HTMLInputElement | null>(null);
const dirFolders = ref<FolderNode[]>([]);
const dirRoot = ref<FolderNode | null>(null);
const picked = ref(new Set<number>());
const pageBox = ref<HTMLInputElement | null>(null);
const pageChecked = computed(() => books.value.length > 0 && books.value.every((book) => picked.value.has(book.id)));
const pagePartial = computed(() => books.value.some((book) => picked.value.has(book.id)) && !pageChecked.value);
const detailId = ref<number | null>(null);
const message = ref("");
const error = ref(false);
watchToastMessage(message, error);
const listLoading = ref(false);
const busy = ref(false);
const blocked = computed(() => listLoading.value || busy.value);
const renaming = ref(new Set<number>());
type OpProgress = {
  label: string;
  primaryLabel: string;
  done: number;
  total: number;
  updated: number;
  written: number;
  failed: number;
};
const opProgress = ref<OpProgress | null>(null);
const RENAME_CONCURRENCY = 4;
const LOCAL_PROGRESS_ID = "local-op";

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
    detail: `${next.primaryLabel} ${next.updated} · 回写 ${next.written} · 失败 ${next.failed}`,
    percent: Math.round((done / total) * 100),
    status: "running",
  });
}

function setOpProgress(next: OpProgress | null) {
  opProgress.value = next;
  syncLocalProgress(next);
}

function bumpOpProgress(patch: Partial<Pick<OpProgress, "done" | "updated" | "written" | "failed">>) {
  const current = opProgress.value;
  if (!current) return;
  const next = {
    ...current,
    done: current.done + (patch.done || 0),
    updated: current.updated + (patch.updated || 0),
    written: current.written + (patch.written || 0),
    failed: current.failed + (patch.failed || 0),
  };
  opProgress.value = next;
  syncLocalProgress(next);
}

type AiChange = {
  id: number;
  title: string;
  before_title?: string;
  fields: { field: string; label: string; before: string; after: string }[];
};

function formatAiChangeLog(change: AiChange) {
  const titleChange = change.fields.find((item) => item.field === "title");
  const before = (titleChange?.before || change.before_title || "—").trim() || "—";
  const after = (titleChange?.after || change.title || "—").trim() || "—";
  if (before === after) return "";
  return `AI修正 书名：${before} → ${after}`;
}

async function waitJobProgress(
  jobId: number,
  label: string,
  primaryLabel: string,
  totalHint: number,
  onProgress?: (progress: Record<string, unknown>, job: Job) => void,
) {
  setOpProgress({
    label,
    primaryLabel,
    done: 0,
    total: Math.max(1, totalHint),
    updated: 0,
    written: 0,
    failed: 0,
  });
  while (true) {
    const job = await api<Job>(`/api/jobs/${jobId}`);
    const progress = job.progress || {};
    const total = Math.max(1, Number(progress.total || totalHint) || 1);
    const done = Math.min(total, Number(progress.done || 0) || 0);
    setOpProgress({
      label,
      primaryLabel,
      done,
      total,
      updated: Number(progress.updated || 0) || 0,
      written: Number(progress.written || 0) || 0,
      failed: Number(progress.failed || 0) || 0,
    });
    onProgress?.(progress, job);
    if (["completed", "failed", "cancelled", "interrupted"].includes(job.status)) return job;
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}
function bookFormats(book: { formats?: string[]; primary_format?: string | null }) {
  const listed = (book.formats || []).map((item) => item.replace(/^\./, "").trim().toLowerCase()).filter(Boolean);
  if (listed.length) return listed;
  const fallback = (book.primary_format || "").replace(/^\./, "").trim().toLowerCase();
  return fallback ? [fallback] : [];
}

function formatLabel(value: string | null | undefined | string[]) {
  if (Array.isArray(value)) {
    const labels = value.map((item) => item.replace(/^\./, "").trim().toUpperCase()).filter(Boolean);
    return labels.length ? labels.join(" · ") : "—";
  }
  const text = (value || "").replace(/^\./, "").trim();
  return text ? text.toUpperCase() : "—";
}

function bookHasFormat(book: { formats?: string[]; primary_format?: string | null }) {
  return bookFormats(book).length > 0;
}

function formatSize(size: number | null | undefined) {
  if (!size || size <= 0) return "—";
  const mb = size / (1024 * 1024);
  if (mb < 0.01) return "0.01 MB";
  return `${mb.toFixed(2)} MB`;
}
const threshold = ref(50);
const moreBox = ref<HTMLDetailsElement | null>(null);
function runMore(action: () => void) {
  if (moreBox.value) moreBox.value.open = false;
  action();
}
const tree = ref<{
  reload: () => Promise<void>;
  setAllVisibility?: (hidden: boolean) => Promise<void>;
  toggleAllVisibility?: () => Promise<void>;
} | null>(null);
const allFoldersHidden = ref(false);
const replaceFind = ref("");
const replaceWith = ref("");
const replaceField = ref<"title" | "author">("title");
const replaceFieldLabel = computed(() => (replaceField.value === "author" ? "作者" : "书名"));
const replaceTerms = computed(() => replaceFind.value.split("\n").filter((item) => item !== ""));
const replaceChoices = computed(() => {
  const seen = new Set<string>();
  const values: string[] = [];
  for (const book of books.value) {
    if (!picked.value.has(book.id)) continue;
    const parts = replaceField.value === "author"
      ? (book.authors_text || "").split("、")
      : [book.title || ""];
    for (const part of parts) {
      const text = part.trim();
      if (!text || seen.has(text)) continue;
      seen.add(text);
      values.push(text);
    }
  }
  return values;
});
function applyReplaceTerms(value: string) {
  const terms = [...replaceTerms.value].sort((a, b) => b.length - a.length);
  let next = value;
  for (const term of terms) next = next.split(term).join(replaceWith.value);
  return next.trim();
}
const replacePreview = computed(() => {
  if (!replaceTerms.value.length) return [];
  return books.value
    .filter((book) => picked.value.has(book.id))
    .flatMap((book) => {
      const before = replaceField.value === "author" ? book.authors_text || "" : book.title || "";
      const after = replaceField.value === "author"
        ? before.split("、").map((name) => applyReplaceTerms(name)).filter(Boolean).join("、")
        : applyReplaceTerms(before);
      if (!before || before === after) return [];
      return [{ id: book.id, before, after }];
    })
    .slice(0, 8);
});
watch(replaceField, () => {
  replaceFind.value = "";
});
function toggleReplaceChoice(value: string) {
  const lines = replaceFind.value.split("\n").filter((item) => item !== "");
  const index = lines.indexOf(value);
  if (index >= 0) lines.splice(index, 1);
  else lines.push(value);
  replaceFind.value = lines.join("\n");
}
const dialog = ref("");
const dialogTitle = ref("");
const dialogValue = ref("");
const newCategory = ref("");
const categories = ref<FolderNode[]>([]);
const categoryQuery = ref("");
const categoryPanel = ref(false);
const categoryList = ref<HTMLElement | null>(null);
const recentPaths = ref<string[]>(readRecentCategories());
const recentCategories = computed(() => {
  const byPath = new Map(categories.value.map((folder) => [folder.relative_path, folder]));
  return recentPaths.value.flatMap((path) => {
    const folder = byPath.get(path);
    return folder ? [folder] : [];
  }).slice(0, 5);
});
const categoryLayout = computed(() => {
  const query = categoryQuery.value.trim().toLowerCase();
  const matched = categories.value.filter((folder) => {
    if (!query) return true;
    return folder.name.toLowerCase().includes(query) || folder.relative_path.toLowerCase().includes(query);
  });
  const grouped = new Map<string, { id: number; name: string; relative_path: string; suffix: string }[]>();
  const loose: FolderNode[] = [];
  for (const folder of matched) {
    const name = folder.name || "";
    const mark = name.indexOf("_");
    if (mark > 0) {
      const key = name.slice(0, mark);
      const items = grouped.get(key) || [];
      items.push({ id: folder.id, name, relative_path: folder.relative_path, suffix: name.slice(mark + 1) || name });
      grouped.set(key, items);
    } else {
      loose.push(folder);
    }
  }
  const sortNames = (items: { suffix: string }[]) => items.slice().sort((a, b) => a.suffix.localeCompare(b.suffix, "zh"));
  const authors = sortNames(grouped.get("作者") || []);
  grouped.delete("作者");
  const groups = [...grouped.entries()]
    .sort((a, b) => a[0].localeCompare(b[0], "zh"))
    .map(([key, items]) => ({ key, items: sortNames(items) }));
  return { loose, authors, groups, shown: matched.length };
});
const categoryHint = computed(() => {
  const totalCount = categories.value.length;
  const shown = categoryLayout.value.shown;
  if (!categoryQuery.value.trim()) return `共 ${totalCount} 个`;
  return `找到 ${shown} 个 / 共 ${totalCount} 个`;
});
const chosenCategoryName = computed(
  () => categories.value.find((folder) => folder.relative_path === dialogValue.value)?.name || "",
);
const classifyShare = ref("");
const smbHost = ref("");
const categoryShare = computed(() => classifyShare.value || (smbHost.value ? "books" : ""));
const moveIds = ref<number[]>([]);
const tagMode = ref("add");
const tagInput = ref("");

watch(() => route.path, async () => {
  unclassified.value = route.path === "/unclassified";
  organized.value = route.path === "/classified";
  selectedFolder.value = null;
  picked.value = new Set();
  suggest.value = "";
  dialog.value = "";
  categoryPanel.value = false;
  dirOpen.value = false;
  dirQuery.value = "";
  if (organized.value) await loadDirFolders();
  else allFoldersHidden.value = false;
  load(1);
});

watch(dialog, (value) => {
  if (value !== "move") categoryPanel.value = false;
});

watch([pageChecked, pagePartial, books], () => {
  if (pageBox.value) pageBox.value.indeterminate = pagePartial.value;
});

watch(recursive, () => load(1));

function queryParams(nextPage?: number) {
  const params = new URLSearchParams({
    sort: sort.value,
    order: order.value,
    q: q.value,
  });
  if (unclassified.value) {
    params.set("unclassified", "1");
    params.set("title_index", "1");
    if (suggest.value) params.set("title_initial", suggest.value);
  }
  if (nextPage) {
    params.set("page", String(nextPage));
    params.set("page_size", String(pageSize));
  }
  params.set("store", store.value);
  if (selectedFolder.value) params.set("folder_id", String(selectedFolder.value.id));
  if (recursive.value) params.set("recursive", "1");
  return params;
}

function initialLabel(name: string) {
  if (name === "#" || name.startsWith("#/") || name === "其他" || name.startsWith("其他/")) return "其他";
  return name;
}

function changeSort() {
  order.value = sort.value === "size" || sort.value === "mtime" ? "desc" : "asc";
  load(1);
}

function toggleSort(key: string) {
  if (sort.value === key) order.value = order.value === "asc" ? "desc" : "asc";
  else {
    sort.value = key;
    order.value = key === "size" || key === "mtime" ? "desc" : "asc";
  }
  load(1);
}

function mark(key: string) {
  if (sort.value !== key) return "";
  return order.value === "desc" ? " ↓" : " ↑";
}

function choose(node: FolderNode) {
  selectedFolder.value = node;
  load(1);
}

function syncAllFoldersHidden(folders: FolderNode[] = dirFolders.value) {
  allFoldersHidden.value = folders.length > 0 && folders.every((item) => !!Number(item.books_hidden || 0));
}

async function onFolderVisibility() {
  await loadDirFolders();
  syncAllFoldersHidden();
  load(1, true);
}

async function onTitleInitialVisibility() {
  await load(1, true);
}

async function toggleTitleInitialVisibility(key: string) {
  const current = suggestions.value.find((item) => item.name === key);
  const next = !Number(current?.books_hidden || 0);
  await api(`/api/title-initials/visibility?store=${store.value}`, {
    method: "POST",
    body: JSON.stringify({ books_hidden: next, key }),
  });
  await load(1, true);
}

async function toggleAllTitleInitialVisibility() {
  const hidden = !allTitleInitialsHidden.value;
  await api(`/api/title-initials/visibility?store=${store.value}`, {
    method: "POST",
    body: JSON.stringify({ books_hidden: hidden }),
  });
  await load(1, true);
}

async function setAllFolderVisibility(hidden: boolean) {
  dirOpen.value = false;
  await api(`/api/folders/visibility?store=${store.value}`, {
    method: "POST",
    body: JSON.stringify({ books_hidden: hidden }),
  });
  const value = hidden ? 1 : 0;
  dirFolders.value = dirFolders.value.map((item) => ({ ...item, books_hidden: value }));
  if (selectedFolder.value && selectedFolder.value.relative_path) {
    selectedFolder.value = { ...selectedFolder.value, books_hidden: value };
  }
  allFoldersHidden.value = hidden;
  await tree.value?.reload?.();
  await load(1, true);
}

async function toggleAllFolderVisibility() {
  if (!dirFolders.value.length) await loadDirFolders();
  const hidden = !(dirFolders.value.length > 0 && dirFolders.value.every((item) => !!Number(item.books_hidden || 0)));
  await setAllFolderVisibility(hidden);
}

async function toggleFolderVisibility(folder: FolderNode) {
  const next = !Number(folder.books_hidden || 0);
  const updated = await api<FolderNode>(`/api/folders/${folder.id}?store=${store.value}`, {
    method: "PATCH",
    body: JSON.stringify({ books_hidden: next }),
  });
  folder.books_hidden = updated.books_hidden ?? (next ? 1 : 0);
  dirFolders.value = dirFolders.value.map((item) => (item.id === folder.id ? { ...item, books_hidden: folder.books_hidden } : item));
  if (selectedFolder.value?.id === folder.id) {
    selectedFolder.value = { ...selectedFolder.value, books_hidden: folder.books_hidden };
  }
  tree.value?.reload?.();
  await load(1, true);
}

function chooseSuggest(name: string) {
  suggest.value = name;
  picked.value = new Set();
  load(1);
}

const dirRootName = computed(() => dirRoot.value?.name || (organized.value ? "books" : "全部"));
const dirIsAll = computed(() => (unclassified.value ? !suggest.value : !selectedFolder.value || selectedFolder.value.id === dirRoot.value?.id));
const dirLabel = computed(() => {
  if (unclassified.value) return suggest.value ? initialLabel(suggest.value) : "全部目录";
  if (!selectedFolder.value) return "全部目录";
  return selectedFolder.value.name;
});
const filteredDirs = computed(() => {
  const query = dirQuery.value.trim().toLowerCase();
  if (unclassified.value) {
    return suggestions.value
      .filter((item) => {
        const label = initialLabel(item.name).toLowerCase();
        return !query || label.includes(query) || item.name.toLowerCase().includes(query);
      })
      .map((item) => ({
        key: item.name,
        label: `${initialLabel(item.name)}（${item.count}）`,
        on: suggest.value === item.name,
        suggest: item.name,
        books_hidden: Number(item.books_hidden || 0),
      }));
  }
  return dirFolders.value
    .filter((folder) => !query || folder.name.toLowerCase().includes(query) || folder.relative_path.toLowerCase().includes(query))
    .map((folder) => ({ key: String(folder.id), label: folder.name, on: selectedFolder.value?.id === folder.id, folder }));
});

async function loadDirFolders() {
  if (!organized.value) return;
  const data = await api<{ items: FolderNode[]; root: FolderNode | null }>(`/api/folders?store=${store.value}`);
  dirFolders.value = data.items;
  dirRoot.value = data.root;
  syncAllFoldersHidden(data.items);
}

async function toggleDir() {
  dirOpen.value = !dirOpen.value;
  if (!dirOpen.value) return;
  dirQuery.value = "";
  await loadDirFolders();
  nextTick(() => dirSearch.value?.focus());
}

function pickDirAll() {
  dirOpen.value = false;
  if (unclassified.value) chooseSuggest("");
  else if (dirRoot.value) choose(dirRoot.value);
  else {
    selectedFolder.value = null;
    load(1);
  }
}

function pickDir(item: { suggest?: string; folder?: FolderNode }) {
  dirOpen.value = false;
  if (item.suggest !== undefined) chooseSuggest(item.suggest);
  else if (item.folder) choose(item.folder);
}

let listRequest = 0;

async function load(next = page.value, quiet = false) {
  const request = ++listRequest;
  const wanted = store.value;
  page.value = next;
  if (!quiet) listLoading.value = true;
  try {
    const data = await api<{ items: BookRow[]; total: number; suggestions?: { name: string; count: number }[] }>(`/api/books?${queryParams(page.value)}`);
    if (request !== listRequest || store.value !== wanted) return;
    books.value = data.items;
    total.value = data.total;
    if (unclassified.value) suggestions.value = data.suggestions || [];
    listingQuery.value = q.value.trim();
    listingSuggest.value = unclassified.value ? suggest.value : "";
    const refreshSelection = unclassified.value || organized.value;
    const selected = refreshSelection ? new Set<number>() : new Set(picked.value);
    for (const book of data.items) {
      if (!bookHasFormat(book)) selected.add(book.id);
    }
    picked.value = selected;
    if (refreshSelection) {
      moveIds.value = [];
      if (dialog.value === "move") dialog.value = "";
    }
  } catch (err) {
    if (request !== listRequest || store.value !== wanted) return;
    message.value = err instanceof ApiError ? err.message : "查询失败";
    error.value = true;
  } finally {
    if (request === listRequest && !quiet) listLoading.value = false;
  }
}

function selectPage() {
  const next = new Set(picked.value);
  for (const book of books.value) next.add(book.id);
  picked.value = next;
}

function togglePage(event: Event) {
  const on = (event.target as HTMLInputElement).checked;
  const next = new Set(picked.value);
  for (const book of books.value) {
    if (on) next.add(book.id);
    else next.delete(book.id);
  }
  picked.value = next;
}

function clearPicked() {
  picked.value = new Set();
}

async function selectResults() {
  await act(async () => {
    const data = await api<{ ids: number[]; total: number }>(`/api/books/ids?${queryParams()}`);
    picked.value = new Set(data.ids);
    message.value = `已选当前结果 ${data.total} 本`;
    error.value = false;
  });
}

function askReplace() {
  if (!picked.value.size) return;
  dialog.value = "replace";
  dialogTitle.value = `替换 ${picked.value.size} 本`;
  replaceField.value = "title";
  replaceFind.value = "";
  replaceWith.value = "";
}

async function confirmReplace() {
  const finds = replaceFind.value.split("\n").filter((item) => item !== "");
  if (!finds.length) {
    message.value = "请选择或填写要替换的文字";
    error.value = true;
    return;
  }
  if (opProgress.value) return;
  const ids = [...picked.value];
  const replacement = replaceWith.value;
  const field = replaceField.value;
  const label = field === "author" ? "作者" : "书名";
  dialog.value = "";
  await act(async () => {
    const job = await api<{ id: number }>(`/api/books/replace-titles?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: ids, finds, replace: replacement, field }),
    });
    message.value = `正在替换 ${ids.length} 本${label}`;
    try {
      const done = await waitJobProgress(job.id, "字符替换", "已替换", ids.length);
      const progress = done.progress || {};
      const updated = Number(progress.updated || 0);
      const written = Number(progress.written || 0);
      const failed = Number(progress.failed || 0);
      if (done.status === "cancelled") {
        message.value = done.message || "替换已取消";
        error.value = false;
        return;
      }
      if (done.status === "failed" && !updated && !failed) {
        message.value = done.message || "替换失败";
        error.value = true;
        return;
      }
      if (!updated && !failed) {
        message.value = `选中的${label}里没有这段文字，未回写`;
        error.value = false;
        return;
      }
      message.value = failed
        ? `已替换 ${updated} 本${label}，回写 ${written} 本，失败 ${failed} 本`
        : `已替换 ${updated} 本${label}，并回写 ${written} 本`;
      error.value = failed > 0 || done.status === "failed";
    } finally {
      setOpProgress(null);
    }
  });
  await load(page.value);
}

async function aiFixPicked() {
  if (!picked.value.size || opProgress.value) return;
  const ids = [...picked.value];
  await act(async () => {
    const job = await api<{ id: number }>(`/api/books/ai-fix?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: ids }),
    });
    message.value = `正在 AI 修正 ${ids.length} 本…`;
    const seen = new Set<number>();
    const logChange = (change: AiChange | null | undefined) => {
      if (!change || seen.has(change.id)) return;
      const text = formatAiChangeLog(change);
      if (!text) return;
      seen.add(change.id);
      pushToast(text, "success", 12000);
    };
    try {
      const done = await waitJobProgress(job.id, "AI修正", "已修正", ids.length, (progress) => {
        logChange(progress.change as AiChange | undefined);
        for (const item of (progress.changes as AiChange[] | undefined) || []) logChange(item);
      });
      const progress = done.progress || {};
      for (const item of (progress.changes as AiChange[] | undefined) || []) logChange(item);
      const updated = Number(progress.updated || 0);
      const written = Number(progress.written || 0);
      const failed = Number(progress.failed || 0);
      const unchanged = Number(progress.unchanged || 0);
      if (done.status === "cancelled") {
        message.value = done.message || "AI修正已取消";
        error.value = false;
        return;
      }
      if (done.status === "failed" && !updated) {
        message.value = done.message || "AI修正失败";
        error.value = true;
        return;
      }
      if (!updated && !failed) {
        message.value = unchanged ? `AI 结果与现有信息一致，未改动 ${unchanged} 本` : "没有需要修正的图书";
        error.value = false;
        return;
      }
      message.value = failed
        ? `已修正 ${updated} 本，回写 ${written} 本，失败 ${failed} 本`
        : `已修正 ${updated} 本，并回写 ${written} 本`;
      error.value = failed > 0 || done.status === "failed";
    } finally {
      setOpProgress(null);
    }
  });
  await load(page.value);
}

function askTags() {
  if (!picked.value.size) return;
  dialog.value = "tags";
  dialogTitle.value = `修改 ${picked.value.size} 本的标签`;
  tagMode.value = "add";
  tagInput.value = "";
}

function tagNames(value: string) {
  return value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean);
}

async function confirmTags() {
  const tags = tagNames(tagInput.value);
  if (tagMode.value !== "remove" && !tags.length) {
    message.value = "请填写要修改的标签";
    error.value = true;
    return;
  }
  const ids = [...picked.value];
  const mode = tagMode.value;
  dialog.value = "";
  await act(async () => {
    const result = await api<{ updated: number; written: number; failed: { error: string }[] }>(`/api/books/tags?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: ids, mode, tags }),
    });
    const failed = result.failed?.length || 0;
    if (!result.updated) {
      message.value = "这些书的标签没有变化，未回写";
      error.value = false;
      return;
    }
    message.value = failed
      ? `已修改 ${result.updated} 本，回写 ${result.written} 本，失败 ${failed} 本`
      : `已修改 ${result.updated} 本，并回写 ${result.written} 本`;
    error.value = failed > 0;
  });
  await load(page.value);
}

async function writeTags() {
  if (!picked.value.size) return;
  if (!window.confirm(`把选中的 ${picked.value.size} 本标签写回各自主格式文件？同书其他格式、未选中的图书不会改动。`)) return;
  await act(async () => {
    const result = await api<{ written: number; failed: { error: string }[] }>(`/api/books/write-tags?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: [...picked.value] }),
    });
    const failed = result.failed?.length || 0;
    message.value = failed ? `已回写 ${result.written} 本，失败 ${failed} 本` : `已回写 ${result.written} 本`;
    error.value = failed > 0;
  });
}

function markRenaming(ids: number[], on: boolean) {
  const next = new Set(renaming.value);
  for (const id of ids) {
    if (on) next.add(id);
    else next.delete(id);
  }
  renaming.value = next;
}

function patchBookTitles(updates: { id: number; title: string }[]) {
  if (!updates.length) return;
  const map = new Map(updates.map((item) => [item.id, item.title]));
  books.value = books.value.map((book) => {
    const title = map.get(book.id);
    if (title === undefined) return book;
    return { ...book, title, title_issue: "", title_suggestion: "" };
  });
}

async function renamePicked() {
  if (!picked.value.size || opProgress.value) return;
  if (!window.confirm(`检查选中的 ${picked.value.size} 本，把书名含《》的改掉，并回写电子书源数据（不改文件夹和文件名）？`)) return;
  const ids = [...picked.value];
  const suggestions = new Map(
    books.value
      .filter((book) => ids.includes(book.id) && book.title_issue === "brackets" && book.title_suggestion)
      .map((book) => [book.id, book.title_suggestion]),
  );
  const updates: { id: number; title: string }[] = [];
  setOpProgress({
    label: "移除《》",
    primaryLabel: "已改",
    done: 0,
    total: ids.length,
    updated: 0,
    written: 0,
    failed: 0,
  });
  markRenaming(ids, true);
  message.value = `正在移除《》 ${ids.length} 本…`;
  error.value = false;
  let cursor = 0;
  async function worker() {
    while (cursor < ids.length) {
      const id = ids[cursor++];
      try {
        const result = await api<{ renamed: number; written: number; failed: { error: string }[] }>(`/api/books/rename-titles?store=${store.value}`, {
          method: "POST",
          body: JSON.stringify({ book_ids: [id] }),
        });
        const failed = result.failed?.length || 0;
        bumpOpProgress({
          done: 1,
          updated: result.renamed || 0,
          written: result.written || 0,
          failed,
        });
        if (result.renamed) {
          const title = suggestions.get(id);
          if (title) updates.push({ id, title });
        }
      } catch {
        bumpOpProgress({ done: 1, failed: 1 });
      }
    }
  }
  try {
    const workers = Array.from({ length: Math.min(RENAME_CONCURRENCY, ids.length) }, () => worker());
    await Promise.all(workers);
    const progress = opProgress.value;
    const renamed = progress?.updated || 0;
    const written = progress?.written || 0;
    const failed = progress?.failed || 0;
    if (!renamed && !written && !failed) {
      message.value = "选中的书里没有带《》的书名";
      error.value = true;
    } else {
      message.value = failed
        ? `已改 ${renamed} 本，回写 ${written} 本，失败 ${failed} 本`
        : `已改 ${renamed} 本，并回写 ${written} 本`;
      error.value = failed > 0;
      if (updates.length) patchBookTitles(updates);
      void load(page.value, true);
    }
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "重命名失败";
    error.value = true;
  } finally {
    markRenaming(ids, false);
    setOpProgress(null);
  }
}

async function stripNumberTitle(book: BookRow) {
  const next = stripLeadingNumber(book.title);
  if (!next || renaming.value.has(book.id)) return;
  markRenaming([book.id], true);
  try {
    const result = await api<{ renamed: number; written: number; failed: { error: string }[] }>(`/api/books/strip-number-titles?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: [book.id] }),
    });
    const failed = result.failed?.length || 0;
    message.value = failed
      ? `已改 ${result.renamed} 本，回写 ${result.written} 本，失败 ${failed} 本`
      : `已改为「${next}」，并回写书名`;
    error.value = failed > 0;
    if (result.renamed) patchBookTitles([{ id: book.id, title: next }]);
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "重命名失败";
    error.value = true;
  } finally {
    markRenaming([book.id], false);
  }
}

function stripLeadingNumber(title: string) {
  const text = (title || "").trim();
  const matched = text.match(/^[0-9０-９]+/);
  if (!matched) return "";
  const digits = matched[0];
  let rest = text.slice(digits.length);
  if (/^[-－~～][0-9０-９]/.test(rest)) return "";
  const hasSeparator = /^[ \t._．、·•+#\-－]+/.test(rest);
  const padded = digits.length >= 2 && /^[0０]/.test(digits);
  if (!hasSeparator && !padded) return "";
  rest = rest.replace(/^[ \t._．、·•+#\-－]+/, "").trim();
  return rest;
}

async function renameMarked(rows: BookRow[]) {
  const marked = rows.filter((book) => book.title_issue === "brackets" && !renaming.value.has(book.id));
  if (!marked.length) {
    if (rows.some((book) => book.title_issue === "brackets")) return;
    message.value = "选中的书里没有带《》的书名";
    error.value = true;
    return;
  }
  const ids = marked.map((book) => book.id);
  const next = marked.length === 1 ? marked[0].title_suggestion : "";
  const updates = marked
    .filter((book) => book.title_suggestion)
    .map((book) => ({ id: book.id, title: book.title_suggestion }));
  markRenaming(ids, true);
  try {
    const result = await api<{ renamed: number; written: number; failed: { error: string }[] }>(`/api/books/rename-titles?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: ids }),
    });
    const failed = result.failed?.length || 0;
    message.value = failed
      ? `已改 ${result.renamed} 本，回写 ${result.written} 本，失败 ${failed} 本`
      : next
        ? `已改为「${next}」，并回写书名`
        : `已改 ${result.renamed} 本，并回写 ${result.written} 本`;
    error.value = failed > 0;
    if (result.renamed) patchBookTitles(updates);
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "重命名失败";
    error.value = true;
  } finally {
    markRenaming(ids, false);
  }
}

async function removeBooks() {
  if (!picked.value.size) return;
  await act(async () => {
    const job = await api<{ id: number }>(`/api/books/delete?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: [...picked.value] }),
    });
    const done = await waitJob(job.id);
    message.value = done.message || done.status;
    error.value = done.status === "failed";
    picked.value = new Set();
  });
  await tree.value?.reload();
  await load(page.value);
}

async function clearRecords() {
  if (!window.confirm("清空本机扫描记录？网盘上的图书文件会保留，清空后需要重新扫描。")) return;
  await act(async () => {
    const result = await api<{ books: number }>(`/api/scan/clear?store=${store.value}`, { method: "POST" });
    picked.value = new Set();
    selectedFolder.value = null;
    message.value = `已清空 ${result.books} 本扫描记录`;
    error.value = false;
  });
  await tree.value?.reload();
  await load(1);
}

function toggle(id: number) {
  const next = new Set(picked.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  picked.value = next;
}

function setPicked(id: number, on: boolean) {
  const next = new Set(picked.value);
  if (on) next.add(id);
  else next.delete(id);
  picked.value = next;
}

const { paintSelect, onPointerDown: onPosterPointerDown, onDragStart: allowPosterDrag } = usePaintSelect<number>({
  cardSelector: ".poster-card",
  isBlocked: () => blocked.value,
  has: (id) => picked.value.has(id),
  set: setPicked,
  parseId: (raw) => {
    const id = Number(raw);
    return Number.isFinite(id) ? id : null;
  },
});

function onPosterDragStart(event: DragEvent, id: number) {
  if (!allowPosterDrag(event)) return;
  drag(event, id);
}

const dragging = ref<number[]>([]);

function drag(event: DragEvent, id: number) {
  const ids = picked.value.has(id) ? [...picked.value] : [id];
  dragging.value = ids;
  event.dataTransfer?.setData("text/plain", ids.join(","));
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
}

async function onDrop(node: FolderNode) {
  const ids = dragging.value.length ? dragging.value : [...picked.value];
  await move(ids, node.relative_path);
}

async function askMove() {
  dialog.value = "move";
  dialogTitle.value = categoryShare.value ? `移动到 ${categoryShare.value}` : "移动到书库下的分类";
  const hint = suggestedTarget();
  dialogValue.value = "";
  newCategory.value = "";
  categoryQuery.value = "";
  moveIds.value = [...picked.value];
  const data = await api<{ items: FolderNode[] }>("/api/folders?store=shelf");
  categories.value = data.items;
  dialogValue.value = folderForSuggestion(hint, data.items);
  categoryPanel.value = false;
}

const GOLDEN_HUE = 137.508;

function toneRange(hue: number) {
  const distance = Math.min(Math.abs(hue - 52), 360 - Math.abs(hue - 52));
  const yellow = Math.max(0, 1 - distance / 40);
  return { top: Math.round(48 - yellow * 14), floor: Math.round(28 - yellow * 6) };
}

function categoryPaint(hue: number, light: number, sat: number) {
  const bottom = Math.max(22, Math.round(light - 12));
  const shifted = (hue + 12) % 360;
  return `linear-gradient(155deg, hsl(${Math.round(hue)} ${Math.round(sat)}% ${Math.round(light)}%), hsl(${Math.round(shifted)} ${Math.min(90, Math.round(sat + 8))}% ${bottom}%))`;
}

const categoryFills = computed(() => {
  const fills = new Map<string, string>();
  const groups = new Map<string, string[]>();
  const singles: string[] = [];
  for (const folder of categories.value) {
    const name = folder.name || "";
    const mark = name.indexOf("_");
    if (mark > 0) {
      const key = name.slice(0, mark);
      const paths = groups.get(key) || [];
      paths.push(folder.relative_path);
      groups.set(key, paths);
    } else {
      singles.push(folder.relative_path);
    }
  }
  const nameOf = new Map(categories.value.map((folder) => [folder.relative_path, folder.name || ""]));
  const suffixOf = (path: string) => {
    const name = nameOf.get(path) || "";
    const mark = name.indexOf("_");
    return mark > 0 ? name.slice(mark + 1) : name;
  };
  const keys = [
    ...[...groups.keys()].map((key) => ({ id: `g:${key}`, label: key })),
    ...singles.map((path) => ({ id: `p:${path}`, label: path })),
  ].sort((a, b) => a.label.localeCompare(b.label, "zh"));
  const hueOf = new Map(keys.map((item, index) => [item.id, (index * GOLDEN_HUE) % 360]));
  for (const path of singles) {
    const hue = hueOf.get(`p:${path}`) ?? 210;
    fills.set(path, categoryPaint(hue, toneRange(hue).top, 76));
  }
  for (const [key, paths] of groups) {
    const ordered = [...paths].sort((a, b) => suffixOf(a).localeCompare(suffixOf(b), "zh"));
    const base = hueOf.get(`g:${key}`) ?? 12;
    const { top, floor } = toneRange(base);
    const span = Math.min(56, 12 + ordered.length * 2);
    ordered.forEach((path, index) => {
      const step = paths.length <= 1 ? 0.5 : index / (paths.length - 1);
      const hue = (base + (step - 0.5) * span + 360) % 360;
      fills.set(path, categoryPaint(hue, top - step * (top - floor), 80 - step * 12));
    });
  }
  return fills;
});

function readRecentCategories() {
  try {
    const parsed = JSON.parse(localStorage.getItem("bm_recent_categories") || "[]");
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string" && item !== "").slice(0, 5);
  } catch {
    return [];
  }
}

function rememberCategory(path: string) {
  const target = path.trim();
  if (!target) return;
  const next = [target, ...recentPaths.value.filter((item) => item !== target)].slice(0, 5);
  recentPaths.value = next;
  localStorage.setItem("bm_recent_categories", JSON.stringify(next));
}

function categoryFill(path: string) {
  return categoryFills.value.get(path) || categoryPaint(210, 42, 74);
}

function openCategoryPanel() {
  categoryQuery.value = "";
  categoryPanel.value = true;
  scrollChosenCategory();
}

function chooseCategory(path: string) {
  dialogValue.value = path;
  newCategory.value = "";
  categoryPanel.value = false;
}

function scrollChosenCategory() {
  nextTick(() => {
    const root = categoryList.value;
    const chosen = dialogValue.value;
    if (!root || !chosen) return;
    const hit = [...root.querySelectorAll<HTMLButtonElement>(".category-card")].find((node) => node.dataset.path === chosen);
    hit?.scrollIntoView({ block: "nearest" });
  });
}

function folderForSuggestion(suggestion: string, folders: FolderNode[]) {
  if (!suggestion) return "";
  if (folders.some((folder) => folder.relative_path === suggestion)) return suggestion;
  const name = suggestion.replace(/^[A-Za-z0-9.]+(?:\.[0-9]+)*\s+/, "").trim();
  const parts = name.split(/[、，,]/).map((item) => item.trim()).filter(Boolean);
  const names = new Set(parts);
  const matched = folders.find((folder) => names.has(folder.name) || names.has(folder.relative_path));
  return matched?.relative_path || "";
}

function suggestedTarget() {
  if (!unclassified.value) return "";
  const chosen = books.value.filter((book) => picked.value.has(book.id));
  const names = new Set(chosen.map((book) => book.suggested_category).filter(Boolean));
  if (chosen.length === picked.value.size && names.size === 1 && chosen.every((book) => book.suggested_category)) {
    return [...names][0] || "";
  }
  return "";
}

function askFolder() {
  dialog.value = "folder";
  dialogTitle.value = categoryShare.value ? `在 ${categoryShare.value} 下新建分类` : "在书库下新建分类";
  dialogValue.value = "";
}

async function confirmDialog() {
  if (dialog.value === "replace") {
    await confirmReplace();
    return;
  }
  if (dialog.value === "tags") {
    await confirmTags();
    return;
  }
  if (dialog.value === "folder") {
    await act(() =>
      api("/api/folders?store=shelf", {
        method: "POST",
        body: JSON.stringify({ parent_id: null, name: dialogValue.value }),
      }),
    );
    if (error.value) return;
    dialog.value = "";
    await tree.value?.reload();
    return;
  }
  if (dialog.value === "move") {
    const fresh = newCategory.value.trim();
    let target = dialogValue.value.trim();
    if (fresh) {
      try {
        const created = await api<{ relative_path: string }>("/api/folders?store=shelf", {
          method: "POST",
          body: JSON.stringify({ parent_id: null, name: fresh }),
        });
        target = created.relative_path;
      } catch (err) {
        message.value = err instanceof ApiError ? err.message : "操作失败";
        error.value = true;
        return;
      }
    }
    if (!target) {
      message.value = "请选择分类，或填写新分类名，例如 小说";
      error.value = true;
      return;
    }
    dialog.value = "";
    await move(moveIds.value, target, true);
  }
}

async function move(ids: number[], target: string, confirmed = false) {
  if (!ids.length) return;
  try {
    const job = await api<{ id: number }>(`/api/moves?store=${store.value}`, {
      method: "POST",
      body: JSON.stringify({ book_ids: ids, target, confirmed: confirmed || ids.length <= threshold.value }),
    });
    rememberCategory(target);
    const done = await waitJob(job.id);
    message.value = done.message || done.status;
    error.value = done.status === "failed";
    picked.value = new Set();
    await tree.value?.reload();
    await load(page.value);
  } catch (err) {
    if (err instanceof ApiError && err.status === 409 && (err.detail as { need_confirm?: boolean })?.need_confirm) {
      const data = await api<{ items: FolderNode[] }>("/api/folders?store=shelf");
      categories.value = data.items;
      categoryQuery.value = "";
      dialog.value = "move";
      dialogTitle.value = "确认批量移动";
      dialogValue.value = target;
      newCategory.value = "";
      moveIds.value = ids;
      scrollChosenCategory();
      return;
    }
    message.value = err instanceof ApiError ? err.message : "移动失败";
    error.value = true;
  }
}

async function renameFolder() {
  const current = selectedFolder.value;
  const name = window.prompt("新的目录名", current?.name || "");
  if (!name || !current || name === current.name) return;
  await act(async () => {
    const updated = await api<FolderNode>(`/api/folders/${current.id}?store=${store.value}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    });
    selectedFolder.value = { ...current, name: updated.name || name, relative_path: updated.relative_path || current.relative_path };
    message.value = `已重命名为「${selectedFolder.value.name}」`;
  });
  if (!error.value) await tree.value?.reload();
}

async function markClassified() {
  if (!selectedFolder.value) return;
  await act(() =>
    api(`/api/folders/${selectedFolder.value!.id}?store=${store.value}`, {
      method: "PATCH",
      body: JSON.stringify({ is_classified: true, cascade: true }),
    }),
  );
  await tree.value?.reload();
  await load(page.value);
}

async function removeFolder() {
  const current = selectedFolder.value;
  if (!current) return;
  await act(async () => {
    await api(`/api/folders/${current.id}?store=${store.value}`, { method: "DELETE" });
    message.value = `已删除空文件夹「${current.name}」`;
  });
  if (error.value) return;
  if (selectedFolder.value?.id === current.id) selectedFolder.value = null;
  await tree.value?.reload();
  await load(1);
}

async function scan() {
  await act(async () => {
    const job = await api<{ id: number }>(`/api/jobs/scan?store=${store.value}`, { method: "POST" });
    message.value = organized.value ? "正在扫描已整理目录" : "正在扫描未分类目录";
    const done = await waitJob(job.id);
    message.value = done.message || done.status;
    error.value = done.status !== "completed";
  });
  await tree.value?.reload();
  await load(1);
}

async function act(fn: () => Promise<unknown>) {
  if (busy.value) return;
  busy.value = true;
  error.value = false;
  try {
    await fn();
  } catch (err) {
    message.value = err instanceof ApiError ? err.message : "操作失败";
    error.value = true;
  } finally {
    busy.value = false;
  }
}

watch([busy, opProgress], ([isBusy, progress]) => {
  if (progress) return;
  if (isBusy) {
    setProgressCard({
      id: LOCAL_PROGRESS_ID,
      title: "操作进行中…",
      percent: null,
      status: "running",
    });
    return;
  }
  clearProgressCard(LOCAL_PROGRESS_ID);
});

onMounted(async () => {
  const settings = await api<{ batch_threshold: number; classify_share?: string; smb_host?: string }>("/api/settings");
  threshold.value = settings.batch_threshold || 50;
  classifyShare.value = settings.classify_share || "";
  smbHost.value = settings.smb_host || "";
  if (organized.value) await loadDirFolders();
  await load(1);
});
</script>
