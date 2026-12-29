import { computed, onBeforeUnmount, ref, shallowRef } from "vue";
import { api } from "../../api";
import type { components } from "../../generated/api";
import { studyChannel, type Card } from "./schedule";

type Catalog = components["schemas"]["StudyCatalog"];
type Attempt = components["schemas"]["Attempt"];

/** 首次主动核对后才响应通知。题库与收藏确认共用读序号，写响应只证明写入成功。 */
export function useStudyDirectory(signal: AbortSignal, accept: (data: Catalog) => void) {
  const readFailed = ref(false);
  const channel = studyChannel();
  let serial = 0;

  let latest: Promise<void>;
  async function refresh() {
    // 短练入口和下一题都要等待最后发出的核对。旧响应先返回时不能按空目录结算。
    let activeRead = read();
    latest = activeRead;
    while (!signal.aborted) {
      await activeRead;
      if (activeRead === latest) return;
      activeRead = latest;
    }
  }

  async function read() {
    if (signal.aborted) return;
    const request = ++serial;
    try {
      const data = await api<Catalog>("/api/study/cards", undefined, signal);
      if (signal.aborted || request !== serial) return;
      readFailed.value = false;
      accept(data);
    } catch {
      if (!signal.aborted && request === serial) readFailed.value = true;
    }
  }

  async function changed() {
    if (signal.aborted) return;
    channel?.postMessage("changed");
    await refresh();
  }

  function sync() {
    if (serial) void refresh();
  }
  window.addEventListener("focus", sync, { signal });
  window.addEventListener("ifgo-reconnected", sync, { signal });
  document.addEventListener(
    "visibilitychange",
    () => {
      if (!document.hidden) sync();
    },
    { signal },
  );
  channel?.addEventListener("message", sync, { signal });
  onBeforeUnmount(() => channel?.close());
  return { readFailed, refresh, changed };
}

export function useStudyCatalog(signal: AbortSignal) {
  const catalog = shallowRef<Catalog>();
  const { readFailed, refresh, changed } = useStudyDirectory(signal, accept);
  const tab = ref<"due" | "all" | "archived">("due");
  const now = computed(() => catalog.value?.now ?? 0);
  const active = computed(() => catalog.value?.cards.filter((c) => c.active && !c.archived) ?? []);
  const due = computed(() => active.value.filter((c) => c.due <= now.value));
  const next = computed(() =>
    active.value.reduce<Card | undefined>(
      (first, c) => (c.due > now.value && (!first || c.due < first.due) ? c : first),
      undefined,
    ),
  );
  const rows = computed(() =>
    tab.value === "due"
      ? due.value
      : (catalog.value?.cards.filter((c) => c.archived === (tab.value === "archived")) ?? []),
  );
  const complete = ref(false);
  // 按出题时的排期核对，评分返回或补评时题目可能已经到期。
  const round = new Map<string, { revision: number; due: number; completed: boolean }>();
  const submissions = new Set<string>();
  let timer: number | undefined;

  function accept(data: Catalog) {
    clearTimeout(timer);
    const wasEmpty = !due.value.length;
    catalog.value = data;
    if (wasEmpty && due.value.length) round.clear();
    for (const c of due.value) {
      round.set(c.edition, { revision: c.revision, due: c.due, completed: false });
    }
    complete.value =
      due.value.length === 0 &&
      round.size > 0 &&
      active.value.filter((c) => {
        const target = round.get(c.edition);
        return target?.completed && c.revision === target.revision + 1;
      }).length === round.size;
    if (next.value) {
      // 一次只等最近的到期点。到时读回服务端时间，避免本机定时器误差提前放题。
      const wait = (next.value.due - data.now) * 1000 - (Date.now() % 1000);
      timer = window.setTimeout(refresh, Math.max(50, Math.min(wait, 2_147_000_000)));
    }
  }

  function attempted(attempt: Attempt, card: Card, retry: boolean) {
    if (!retry && attempt.action !== "reveal") submissions.add(attempt.request_id);
    const target = round.get(card.edition);
    if (
      target &&
      submissions.has(attempt.request_id) &&
      attempt.status === "scored" &&
      attempt.advanced &&
      attempt.at >= target.due &&
      attempt.revision === target.revision &&
      card.revision === target.revision + 1
    ) {
      target.completed = true;
    }
    void changed();
  }

  onBeforeUnmount(() => clearTimeout(timer));
  return { catalog, readFailed, tab, rows, active, due, next, now, complete, refresh, changed, attempted };
}
