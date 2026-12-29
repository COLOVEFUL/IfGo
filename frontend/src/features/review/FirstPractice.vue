<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from "vue";
import UiButton from "../../ui/UiButton.vue";
import { t } from "../../i18n";
import type { FirstState } from "./practice-entry";

const props = defineProps<{ state: FirstState }>();
defineEmits<{ side: [number]; control: []; watch: []; leave: [] }>();
const heading = ref<HTMLElement>();
const dialog = ref<HTMLDialogElement>();
onMounted(() => { dialog.value?.showModal(); heading.value?.focus(); });
onBeforeUnmount(() => dialog.value?.close());
watch(() => props.state.side, () => heading.value?.focus(), { flush:"post" });
</script>

<template>
  <dialog class="first-practice" ref="dialog" aria-labelledby="first-heading" @cancel.prevent="$emit('leave')" @keydown.esc.stop.prevent="$emit('leave')">
    <div>
      <h2 id="first-heading" tabindex="-1" ref="heading">{{ t("first.start") }}</h2>
      <p role="status">{{ state.loading ? t("rec.loading") : state.side == null ? t("first.color")
        : state.changed ? t(state.target ? "recent.changed" : "err.record_stale") : state.checking ? t("rec.loading") : state.failed ? t("rv.analysis_failed") : state.empty ? t("practice.empty")
        : t("first.wait", { color: t(state.side === 1 ? "stone.black" : state.side === 2 ? "stone.white" : "practice.both") }) }}</p>
      <div v-if="!state.loading && state.side == null" class="first-choices">
        <UiButton v-for="side in [1, 2, 0]" :key="side" :data-first-side="side" @click="$emit('side', side)">
          <i v-if="side" class="stone-ico" :class="side === 1 ? 'b' : 'w'"></i>
          {{ t(side === 1 ? "stone.black" : side === 2 ? "stone.white" : "practice.both") }}
        </UiButton>
      </div>
      <p v-if="state.running || (state.failed && state.done)">{{ state.failed ? t("practice.title") : t(state.paused ? "queue.paused" : state.queued ? "queue.queued" : "library.running") }} · {{ state.done }} / {{ state.total }}</p>
      <div class="first-choices">
        <UiButton v-if="!state.changed && (state.running || state.failed)" id="first-control" @click="$emit('control')">
          {{ t(state.failed ? "queue.retry" : state.paused ? "queue.resume" : "queue.pause") }}
        </UiButton>
        <UiButton v-if="!state.changed && !state.loading" id="first-watch" @click="$emit('watch')">{{ t("strength.jump") }}</UiButton>
        <UiButton id="first-leave" @click="$emit('leave')">{{ t("nav.desk") }}</UiButton>
      </div>
    </div>
  </dialog>
</template>

<style>
#screen-review:has(> .first-practice) > :not(.first-practice) { visibility:hidden !important }
.first-practice { width:100vw; height:100dvh; margin:0; max-width:none; max-height:none; border:0; color:var(--ink); position:fixed; inset:0; z-index:30; display:grid; place-items:center; padding:20px; overflow:auto; background:var(--bg) }
.first-practice>div { max-width:31rem; padding:24px; background:var(--surface, white); border-radius:16px; text-align:center }
.first-practice h2 { font:700 28px/1.4 var(--serif); outline:none }
.first-practice p { margin:18px 0; font-variant-numeric:tabular-nums }
.first-choices { display:flex; align-items:center; justify-content:center; flex-wrap:wrap; gap:9px; margin-top:16px }
.first-choices .btn { min-height:44px }
</style>
