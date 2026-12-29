<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from "vue";
import { api } from "../../api";
import type { components } from "../../generated/api";
import UiButton from "../../ui/UiButton.vue";
import { t } from "../../i18n";
import { studyChannel } from "./schedule";

defineEmits<{ start: [] }>();
const count = ref<number>();
const failed = ref(false);
const life = new AbortController();
const signal = life.signal;
const channel = studyChannel();
let serial = 0;
let timer: number | undefined;

async function refresh() {
  const id = ++serial;
  clearTimeout(timer);
  try {
    const next = await api<components["schemas"]["DueSummary"]>("/api/study/due", undefined, signal);
    if (signal.aborted || id !== serial) return;
    count.value = next.count;
    failed.value = false;
    // 到期时重新核对，休眠唤醒或其他页面修改也主动更新。
    const delay = next.upcoming == null ? 60000 : (next.upcoming - next.now) * 1000;
    timer = window.setTimeout(refresh, Math.max(100, Math.min(delay, 60000)));
  } catch {
    if (!signal.aborted && id === serial) failed.value = true;
  }
}
onMounted(() => {
  void refresh();
  channel?.addEventListener("message", refresh, { signal });
  window.addEventListener("focus", refresh, { signal });
  window.addEventListener("ifgo-reconnected", refresh, { signal });
  window.addEventListener("ifgo-study-return", refresh, { signal });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) void refresh(); }, { signal });
});
onBeforeUnmount(() => {
  life.abort();
  channel?.close();
  clearTimeout(timer);
});
</script>

<template>
  <div v-if="failed || count != null" class="due-practice">
    <template v-if="failed">
      <span>{{ t("study.read_failed") }}</span>
      <UiButton @click="refresh">{{ t("study.refresh") }}</UiButton>
    </template>
    <template v-else>
      <span id="due-count">{{ t("batch.count", { n: count ?? 0 }) }}</span>
      <UiButton v-if="count" id="due-start" variant="primary" @click="$emit('start')">
        {{ t("batch.start", { n: Math.min(3, count) }) }}
      </UiButton>
    </template>
  </div>
</template>

<style>
.due-practice { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-bottom:12px; font-size:14px; color:var(--ink-dim) }
.due-practice:has(#due-start) { padding:10px 14px; background:var(--soft); border-radius:10px; font-weight:600; color:var(--jade) }
</style>
