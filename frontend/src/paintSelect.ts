import { onUnmounted, ref } from "vue";

type PaintState<K extends string | number> = {
  mode: boolean;
  selecting: boolean;
  visited: Set<K>;
  slid: boolean;
  startId: K;
};

type Options<K extends string | number> = {
  /** 卡片根节点选择器，如 .poster-card / .dup-card */
  cardSelector: string;
  /** data 属性名，默认 bookId → data-book-id */
  dataAttr?: string;
  isBlocked?: () => boolean;
  has: (id: K) => boolean;
  set: (id: K, on: boolean) => void;
  parseId: (raw: string) => K | null;
};

/** 按住左键滑动，连续勾选/取消多个卡片。 */
export function usePaintSelect<K extends string | number>(options: Options<K>) {
  const paintSelect = ref<PaintState<K> | null>(null);
  const dataKey = options.dataAttr || "bookId";

  function apply(id: K) {
    const state = paintSelect.value;
    if (!state || state.visited.has(id)) return;
    state.visited.add(id);
    options.set(id, state.mode);
  }

  function idFromPoint(clientX: number, clientY: number) {
    const el = document.elementFromPoint(clientX, clientY);
    const card = el?.closest?.(options.cardSelector) as HTMLElement | null;
    if (!card) return null;
    const raw = card.dataset[dataKey];
    if (raw === undefined) return null;
    return options.parseId(raw);
  }

  function onMove(event: PointerEvent) {
    const state = paintSelect.value;
    if (!state) return;
    const id = idFromPoint(event.clientX, event.clientY);
    if (id === null) return;
    if (id !== state.startId) {
      if (!state.slid && !state.selecting) apply(state.startId);
      state.slid = true;
    }
    apply(id);
  }

  function end() {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", end);
    window.removeEventListener("pointercancel", end);
    paintSelect.value = null;
  }

  function onPointerDown(event: PointerEvent, id: K) {
    if (event.button !== 0 || options.isBlocked?.()) return;
    const target = event.target as Element | null;
    if (target?.closest("button, input, .book-title, a")) return;
    const selecting = !options.has(id);
    paintSelect.value = {
      mode: selecting,
      selecting,
      visited: new Set(),
      slid: false,
      startId: id,
    };
    if (selecting) apply(id);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }

  /** 滑动勾选时禁止 HTML5 拖拽；点在已选卡片上未滑动则可拖拽移动。 */
  function onDragStart(event: DragEvent) {
    const state = paintSelect.value;
    if (state && (state.slid || state.selecting)) {
      event.preventDefault();
      return false;
    }
    end();
    return true;
  }

  onUnmounted(end);

  return { paintSelect, onPointerDown, onDragStart, endPaintSelect: end };
}
