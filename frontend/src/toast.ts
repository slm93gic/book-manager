import { reactive, watch, type Ref, type WatchStopHandle } from "vue";

export type ToastKind = "info" | "success" | "error";

export type ToastItem = {
  id: number;
  text: string;
  kind: ToastKind;
  createdAt: number;
};

export type ProgressCard = {
  id: string;
  title: string;
  detail?: string;
  percent: number | null;
  status?: string;
  href?: string;
};

const MAX_TOASTS = 8;
const DEFAULT_TTL = 10000;

let seq = 1;
const timers = new Map<number, number>();

export const toastState = reactive({
  items: [] as ToastItem[],
  progress: [] as ProgressCard[],
});

export function dismissToast(id: number) {
  const timer = timers.get(id);
  if (timer) {
    window.clearTimeout(timer);
    timers.delete(id);
  }
  toastState.items = toastState.items.filter((item) => item.id !== id);
}

export function pushToast(text: string, kind: ToastKind = "info", ttl = DEFAULT_TTL) {
  const value = String(text || "").replace(/\s+/g, " ").trim();
  if (!value) return;
  const id = seq++;
  toastState.items = [...toastState.items.slice(-(MAX_TOASTS - 1)), { id, text: value, kind, createdAt: Date.now() }];
  if (ttl > 0) {
    timers.set(
      id,
      window.setTimeout(() => dismissToast(id), ttl),
    );
  }
}

export function setProgressCard(card: ProgressCard) {
  const next = toastState.progress.filter((item) => item.id !== card.id);
  next.push(card);
  toastState.progress = next;
}

export function clearProgressCard(id: string) {
  toastState.progress = toastState.progress.filter((item) => item.id !== id);
}

export function replaceProgressGroup(prefix: string, cards: ProgressCard[]) {
  const kept = toastState.progress.filter((item) => !item.id.startsWith(prefix));
  toastState.progress = [...kept, ...cards];
}

export function toastFromButton(el: HTMLElement) {
  if (el.closest(".toast-stack")) return;
  if (el instanceof HTMLButtonElement && el.disabled) return;
  if (el.getAttribute("aria-disabled") === "true") return;
  const title = (el.getAttribute("title") || "").trim();
  const aria = (el.getAttribute("aria-label") || "").trim();
  const text = (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim();
  const label = title || aria || text;
  if (!label || label.length > 80) return;
  pushToast(label, "info", 4500);
}

export function watchToastMessage(message: Ref<string>, error?: Ref<boolean | string>) {
  let last = "";
  const stop: WatchStopHandle = watch(
    message,
    (value) => {
      const text = String(value || "").trim();
      if (!text || text === last) return;
      last = text;
      const bad = error ? !!error.value : /失败|错误/.test(text);
      pushToast(text, bad ? "error" : "success");
    },
    { flush: "post" },
  );
  return stop;
}

export function watchToastProgress(
  source: Ref<{
    label: string;
    done: number;
    total: number;
    detail?: string;
    status?: string;
  } | null>,
  id = "local-op",
) {
  return watch(
    source,
    (value) => {
      if (!value) {
        clearProgressCard(id);
        return;
      }
      const total = Math.max(1, Number(value.total) || 1);
      const done = Math.max(0, Math.min(total, Number(value.done) || 0));
      setProgressCard({
        id,
        title: `${value.label} ${done} / ${total}`,
        detail: value.detail,
        percent: Math.round((done / total) * 100),
        status: value.status || "running",
      });
    },
    { deep: true, immediate: true },
  );
}
