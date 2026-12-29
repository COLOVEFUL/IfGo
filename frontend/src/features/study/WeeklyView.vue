<script setup lang="ts">
import { computed, ref, shallowRef, onMounted, onBeforeUnmount, watch } from "vue";
import { api } from "../../api";
import type { components } from "../../generated/api";
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import { studyTime, type Card } from "./schedule";
import { recap } from "./week";
const props = defineProps<{ cards: Card[]; now:number; busy:boolean }>();
defineEmits<{ practice:[card:Card] }>();
const log = shallowRef<components["schemas"]["WeeklyLog"]>();
const issue = ref(false);
const signal = new AbortController();
let timer:ReturnType<typeof setTimeout> | undefined;
let serial=0;
async function refresh() {
  const token=++serial;
  clearTimeout(timer);
  log.value=undefined;
  issue.value = false;
  try {
    const data = await api<components["schemas"]["WeeklyLog"]>("/api/study/week", undefined, signal.signal);
    if (signal.signal.aborted || token!==serial) return;
    log.value=data;
    const date=new Date(data.now*1000);
    date.setHours(24,0,0,0);
    timer=setTimeout(refresh,Math.max(250,date.getTime()-data.now*1000));
  } catch { if (token===serial) issue.value = true; }
}
onMounted(()=>{
  void refresh();
  window.addEventListener("focus",refresh,{signal:signal.signal});
});
watch(()=>props.cards,refresh);
onBeforeUnmount(()=>{signal.abort();clearTimeout(timer);});
const rows = computed(()=>recap(props.cards,log.value?.entries ?? [],log.value?.now ?? props.now));
</script>

<template>
  <div class="weekly-view">
    <h3>{{ t("week.title") }}</h3>
    <p>{{ t("week.rule") }}</p>
    <p role="alert" v-if="issue">{{ t("study.read_failed") }}
      <UiButton @click="refresh">{{ t("study.refresh") }}</UiButton>
    </p>
    <p v-else-if="!log" role="status">{{ t("study.working") }}</p>
    <p v-else-if="!rows.length">{{ t("week.empty") }}</p>
    <article v-for="{card,samples,state,recent} in rows" :key="card.edition">
      <div>
        <strong>{{ t(state) }}</strong> · {{ t("study.id",{id:card.exercise.slice(0,6)}) }}
        · {{ t("study.edition",{v:card.number}) }} · {{ t("week.n",{n:samples.length}) }}
        <p v-if="!samples.length">{{ studyTime(recent) }} · {{ t("week.unscored") }}</p>
        <p v-for="a in samples" :key="a.at">{{ studyTime(a.at) }} · {{ t("week.loss",{loss:a.loss!.toFixed(2)}) }}</p>
      </div>
      <UiButton class="week-open" :disabled="busy" @click="$emit('practice',card)">
        {{ t("week.open") }}
      </UiButton>
    </article>
    <p v-if="rows.length">{{ t("study.early_note") }}</p>
  </div>
</template>
<style>
.weekly-view article { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; padding:16px 0; border-top:1px solid var(--panel-edge) }
.weekly-view article p { font-variant-numeric:tabular-nums; margin:5px 0; color:var(--ink-dim) }
.weekly-view strong { color:var(--jade) }
</style>
