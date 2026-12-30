<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, onUpdated, ref, shallowRef, useTemplateRef, watch } from "vue";
import { isScreen, showScreen } from "../../app/ports";
import { t } from "../../i18n";
import type { KeyMove } from "../../key-moves";
import { analysisSource } from "../../model-label";
import type { DeskModel } from "../../screens/menu";
import UiButton from "../../ui/UiButton.vue";
import StudyClock from "../study/StudyClock.vue";
import { comparison, initialSide, performanceReport, type Color, type Segment } from "./performance";
import { profiles } from "./rank";
import type { StrengthTracker, ReportContext } from "./useStrength";
import QuickStrength from "./QuickStrength.vue";
import StrengthBoard from "./StrengthBoard.vue";
import StrengthSegments from "./StrengthSegments.vue";
import StrengthProfiles from "./StrengthProfiles.vue";

const props = defineProps<{source:ReportContext; desk:DeskModel; tracker:StrengthTracker}>();
const emit = defineEmits<{
  close: [];
  stale: [];
  reload: [];
  engine: [];
  visit: [source:ReportContext, target:KeyMove, questions:KeyMove[], retry:boolean];
}>();
const dialog = useTemplateRef<HTMLDialogElement>("dialog");
const title = useTemplateRef<HTMLElement>("title");

const {saving,checking,ready,refresh,wait,stale} = props.tracker;
const record = computed(() => props.source.record);
const parts = shallowRef<Segment[]>([]);
const side = ref<Color>(1);
const index = ref(0);
const phases = ref(false);
const profileLabels = profiles.map(p=>Number(p.slice(0,-1)).toFixed(1)+p.slice(-1).toUpperCase()).join(" / ");
const panel = useTemplateRef<InstanceType<typeof StrengthProfiles>>("profilePanel");
const label = (s:number) => t(s === 1 ? "stone.black" : "stone.white");
const row = computed(() => parts.value[index.value]?.sides[side.value-1]);
const first = computed(() => row.value?.first);
const disabled = computed(() => saving.value || checking.value || !ready.value);

// 复盘推荐更新时沿用已核实的分段及原筛选，不重复扫描全谱。
watch([() => record.value.analysis, () => record.value.moves, () => props.source.state], () => {
  if (props.source.state !== "done") return;
  parts.value = performanceReport(record.value,phases.value);
  index.value = 0;
  if (!parts.value.length) return;
  side.value = initialSide(record.value,props.source.filter,parts.value[0]);
}, {immediate:true});
function selectMode(value:boolean) {
  phases.value = value;
  index.value = 0;
  parts.value = performanceReport(record.value,value);
}
const insight = computed(() => {
  const c = !index.value && comparison(parts.value,side.value);
  if (!c) return t("strength.reason");
  const prev = parts.value[c.index-1], cur = parts.value[c.index];
  return t("strength.comparison",{a:prev.start,b:prev.end,c:cur.start,d:cur.end,
    rate:c.rate.toFixed(1),from:c.from.toFixed(1),to:c.to.toFixed(1)});
});
const where = computed(() => {
  const n = first.value?.n;
  if (!n) return "";
  const block = parts.value.length===1 ? parts.value[0] :
    parts.value.find((p,i) => i>0 && p.start<=n && n<=p.end)!;
  return t("strength.focusCount",{side:label(side.value),a:block.start,b:block.end,
    n:block.sides[side.value-1].questions.length});
});
watch(stale, value => { if (value) emit("stale"); });
function tab(event: KeyboardEvent) {
  if (!dialog.value?.open) return;
  const items = [...dialog.value.querySelectorAll<HTMLElement>("button:enabled, summary, select:enabled")]
    .filter(item => item.getClientRects().length);
  const i = items.findIndex(el => el === document.activeElement);
  const next = event.shiftKey ? (i <= 0 ? items.length - 1 : i - 1) : (i + 1) % items.length;
  items[next]?.focus();
}
onUpdated(() => {
  if (dialog.value?.open && document.activeElement === document.body)
    title.value?.focus({preventScroll:true});
});

function close() {
  dialog.value?.close();
  emit("close");
}
function home() {
  close();
  showScreen("menu");
}
function resume() {
  close();
  showScreen("play");
}

async function visit(retry:boolean, move?:KeyMove) {
  const selected = row.value;
  const data = record.value.analysis;
  const target = move ?? selected?.first;
  if (disabled.value || !selected || !target || !selected.moves.includes(target) ||
      !data || !(await refresh(true))) return;
  if (!dialog.value?.open || row.value !== selected || record.value.analysis !== data ||
      !ready.value || !isScreen("review")) return;
  close();
  emit("visit",props.source,target,selected.questions,retry);
}
function escape() {
  if (!panel.value?.dismiss()) close();
}
onMounted(()=>{
  dialog.value!.showModal();
  title.value!.focus({preventScroll:true});
});
onBeforeUnmount(()=>dialog.value?.close());
</script>

<template>
  <dialog id="strength-report" class="dialog guard" ref="dialog" aria-labelledby="strength-title"
    @cancel.prevent="escape" @keydown.stop @keydown.tab.prevent="tab">
    <div class="strength-top">
      <div class="strength-heading strength-row">
        <h2 ref="title" tabindex="-1" id="strength-title">{{ t("strength.title") }}</h2>
        <UiButton id="strength-close" @click="close">{{ t("strength.close") }}</UiButton>
      </div>
      <StudyClock v-if="(desk.game && !desk.game.takeover) || desk.session?.paused" :model="desk" :resume="resume" :home="home" />
    </div>
    <QuickStrength v-if="!stale" :key="record.record_version" :record="record" />
    <div v-if="wait" class="strength-wait">
      <p role="status">{{ wait }}</p>
      <UiButton v-if="stale" id="strength-reread" @click="close(); emit('reload')">{{ t("strength.reread") }}</UiButton>
      <UiButton v-else @click="close">{{ t("strength.back") }}</UiButton>
    </div>
    <template v-else-if="parts.length && row">
      <div class="strength-layout">
        <StrengthProfiles ref="profilePanel" :record="record" :tracker="tracker" @engine="close(); emit('engine')" />
        <section class="strength-practice">
          <div class="strength-row">
            <h3>{{ t("strength.focus") }}</h3>
            <div class="strength-pick" role="group" :aria-label="t('strength.side')">
              <UiButton v-for="s in ([1,2] as const)" :key="s" :data-color="s" variant="choice"
                :pressed="side===s" @click="side=s">{{ label(s) }}</UiButton>
            </div>
          </div>
          <template v-if="first">
            <StrengthBoard :record="record" :question="first" />
            <p class="strength-caption">{{ t("strength.before",{n:first.n,side:label(side)}) }}</p>
            <div class="strength-lead" aria-live="polite">
              <b>{{ where }}</b><p>{{ insight }}</p>
            </div>
            <div class="strength-links">
              <UiButton variant="primary" :id="'strength-retry-'+side" @click="visit(true)" :disabled="disabled">
                {{ t("practice.short",{color:label(side),n:first.n}) }}
              </UiButton>
              <UiButton :id="'strength-view-'+side" @click="visit(false)" :disabled="disabled"
                :aria-label="t('strength.jumpLabel',{side:label(side),n:first.n})">{{ t("strength.jump") }}</UiButton>
            </div>
          </template>
          <p v-else class="strength-empty" role="status">{{ row.rated ? t("strength.none") : t("strength.noRated") }}</p>
        </section>
        <StrengthSegments :parts="parts" :side="side" v-model:index="index" :phases="phases"
          :disabled="disabled" @mode="selectMode" @jump="visit(false,$event)" />
      </div>
      <div class="strength-bottom">
        <p v-if="!record.player_color">{{ t("strength.identity") }}</p>
        <p v-if="!record.result || record.result==='?'">{{ t("strength.unknown") }}</p>
        <details>
          <summary>{{ t("strength.explain") }}</summary>
          <p>{{ analysisSource(record.analysis?.model,record.analysis?.visits) }} · {{ record.analysis?.backend }}</p>
          <p>{{ t("strength.rules") }}</p><p>{{ t("strength.tip") }}</p>
          <p>{{ t("strength.adjustRule") }}</p><p>{{ t("strength.sample") }}</p>
          <p>{{ t("model.human") }} · {{ profileLabels }}</p>
          <p>{{ t("strength.how") }}</p><p>{{ t("strength.limits") }}</p>
        </details>
      </div>
    </template>
  </dialog>
</template>

<style src="./strength.css"></style>
