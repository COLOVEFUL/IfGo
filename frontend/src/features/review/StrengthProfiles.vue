<script setup lang="ts">
import { computed, nextTick, ref, useTemplateRef, watch } from "vue";
import { stateSynchronized } from "../../api";
import { errPayloadText, t } from "../../i18n";
import type { RecordDetail, StrengthSide } from "../../types";
import UiButton from "../../ui/UiButton.vue";
import { rank, rankRange, profiles, ticks } from "./rank";
import { planned, type StrengthTracker } from "./useStrength";

const props = defineProps<{ record:RecordDetail; tracker:StrengthTracker }>();
const emit = defineEmits<{engine:[]}>();
const {snapshot,fault,saving,checking,busy,ready,refresh,control} = props.tracker;
const record = computed(() => props.record);
const names = computed(() => [record.value.black,record.value.white]);
const label = (side:number) => t(side === 1 ? "stone.black" : "stone.white");
const missing = computed(() => snapshot.value?.sides.some(side =>
  ["engine.human_model_required","strength.weights","engine.not_ready"].includes(side.reason?.code ?? "")));
const eligible = computed(() => snapshot.value?.sides.filter(s=>s.status === "ready") ?? []);
const action = computed(() => {
  if (busy.value) return t("strength.cancel");
  if (eligible.value.length === 2 && ["error","cancelled"].includes(snapshot.value?.state ?? "")) return t("strength.retry");
  if (eligible.value.length === 1) return t("strength.single",{side:label(eligible.value[0].color)});
  return t("strength.start");
});
function headline(side?: StrengthSide) {
  if (!stateSynchronized.value) return t("strength.checking");
  if (!record.value.analysis_revision || fault.value) return t("strength.unavailable");
  if (!side) return t("strength.checking");
  switch (side.status) {
    case "estimated": return side.rating ? t("strength.range",{ranks:rank(side.rating.center)}) : "—";
    case "ai": return t("strength.aiTitle");
    case "too_short": return t("strength.short");
    case "unsupported": return t("strength.special");
    case "ready": return t("strength.ready");
    case "pending": return t("strength.pending");
    case "indistinct": return t("strength.indistinctTitle");
    default: return t("strength.unavailable");
  }
}
function note(side?:StrengthSide) {
  if (!side || fault.value || !stateSynchronized.value) return "";
  if (side.reason?.code === "engine.human_model_required") return t("strength.missing");
  if (side.reason) return errPayloadText(side.reason);
  const count=planned(side);
  const level=t(count>=32?"strength.standard":count>=24?"strength.enough":"strength.limited");
  const quality=[level,side.extra?t("strength.extra",{n:side.extra}):""].filter(Boolean).join(" · ");
  if (side.status === "ready") return t("strength.eligible",{n:side.eligible ?? 0})+" · "+quality;
  const n = t("strength.status",{n:side.eligible ?? 0,m:side.sampled})+" · "+quality;
  if (side.status === "indistinct") return t("strength.indistinct")+" "+n;
  if (!side.rating) return n;
  const {low,high} = side.rating;
  const end = low === 0 && high === 13 ? t("strength.bothLimits") :
    low === 0 ? t("strength.lower") : high === 13 ? t("strength.upper") : "";
  const wide = high-low >= 2 ? t("strength.wide") : "";
  return [n,end,wide].filter(Boolean).join(" · ");
}


const confirmedJob = ref<string>();
const keep = useTemplateRef<InstanceType<typeof UiButton>>("keep");
const start = useTemplateRef<InstanceType<typeof UiButton>>("start");
const disabled = computed(() => saving.value || !ready.value || checking.value);
const tracks = computed(() => !fault.value && stateSynchronized.value ? snapshot.value?.sides.map(s => s.rating) ?? [] : []);
const percent = (i:number) => (100 * i / 13)+"%";
watch([() => snapshot.value?.job_id,busy],() => { confirmedJob.value = undefined; });

function request() {
  if (!busy.value) {
    const scope = eligible.value.length === 2 ? "both" : eligible.value[0]?.color === 1 ? "black" : "white";
    void control(scope);
  } else if (snapshot.value?.job_id) {
    confirmedJob.value = snapshot.value.job_id;
    void nextTick(() => keep.value?.focus());
  }
}
function confirmCancel() {
  if (snapshot.value?.scope && confirmedJob.value) void control(snapshot.value.scope,confirmedJob.value);
  confirmedJob.value = undefined;
}
function dismiss() {
  if (!confirmedJob.value) return false;
  confirmedJob.value = undefined;
  void nextTick(() => start.value?.focus());
  return true;
}
defineExpose({dismiss});
</script>

<template>
  <section class="strength-profiles">
    <div class="strength-row">
      <h3>{{ t("strength.chart") }}</h3>
      <small>{{ t("strength.experiment") }}</small>
    </div>
    <div class="strength-sides">
      <div v-for="(name,i) in names" :key="i" :data-player="i+1">
        <div class="strength-player">
          <i class="stone-ico" :class="i ? 'w' : 'b'"></i>
          <b>{{ label(i+1) }}</b>
          <span :title="name">{{ name }}</span>
        </div>
        <strong :class="{estimated:tracks[i]}">{{ headline(snapshot?.sides[i]) }}</strong>
        <span class="strength-band" v-if="tracks[i]">{{t("strength.band",{range:rankRange(tracks[i]!)})}}</span>
        <small>{{ note(snapshot?.sides[i]) }}</small>
      </div>
    </div>
    <div v-if="!fault && tracks.some(Boolean)" class="strength-ladder" aria-hidden="true">
      <div class="strength-line" v-for="(range,i) in tracks" :key="i" :class="{absent:!range}">
        <i v-for="j in ticks" :key="j" class="strength-dot" :style="{left:percent(j)}"></i>
        <template v-if="range">
          <i class="strength-range" :class="{white:i}" :style="{left:percent(range.low),right:percent(13-range.high)}"></i>
          <i class="stone-ico" :class="i?'w':'b'" :style="{left:percent(range.center)}"></i>
        </template>
      </div>
      <div class="strength-scale"><span v-for="p in ticks" :key="p">{{ rank(p) }}</span></div>
    </div>
    <small v-if="tracks.some(Boolean)">{{t("strength.gap")}}</small>
    <div v-if="snapshot && busy" class="strength-progress">
      <span>{{ t("strength.progress",{n:snapshot.completed,m:snapshot.total}) }}</span>
      <span v-if="snapshot.eta">{{ t("strength.eta",{n:snapshot.eta}) }}</span>
      <progress :value="snapshot.completed" :max="snapshot.total" :aria-label="t('strength.title')"></progress>
    </div>
    <div v-if="confirmedJob && busy" class="strength-confirm" role="group" :aria-label="t('strength.cancel')">
      <p>{{ t("strength.cancelWarning") }}</p>
      <div class="strength-controls">
        <UiButton id="strength-keep" ref="keep" @click="dismiss">{{ t("strength.keep") }}</UiButton>
        <UiButton variant="danger" id="strength-confirm" @click="confirmCancel" :disabled="disabled">{{ t("strength.cancel") }}</UiButton>
      </div>
    </div>
    <div v-else class="strength-controls">
      <UiButton v-if="fault && ready" @click="refresh(true)" :disabled="checking">{{ t("strength.reload") }}</UiButton>
      <UiButton v-else-if="missing" id="strength-engine" @click="emit('engine')">{{ t("strength.engine") }}</UiButton>
      <template v-else-if="snapshot?.basis && (busy || eligible.length)">
        <UiButton id="strength-action" ref="start" :variant="busy ? 'normal':'primary'" @click="request" :disabled="disabled">
          {{ action }}
        </UiButton>
        <template v-if="!busy && eligible.length===2">
          <UiButton v-for="s in eligible" :key="s.color" :id="'strength-only-'+s.color" :disabled="disabled"
            @click="control(s.color === 1 ? 'black' : 'white')">{{ t("strength.only",{side:label(s.color)}) }}</UiButton>
        </template>
      </template>
    </div>
    <div class="strength-feedback" role="status">
      <small v-if="snapshot?.from_disk">{{t("strength.cached")}}</small>
      <small v-else-if="snapshot?.memory_only">{{t("strength.memoryOnly")}}</small>
      <p v-if="fault" class="strength-error">{{ fault }}</p>
      <p v-else-if="!record.analysis_revision">{{ t("strength.legacy") }}</p>
      <p v-else-if="snapshot?.error" class="strength-error">{{ errPayloadText(snapshot.error) }}</p>
      <p v-else-if="snapshot?.state==='cancelled'">{{ t("strength.cancelled") }}</p>
      <p v-else-if="snapshot?.state==='queued'">{{ t("strength.queued") }}</p>
      <p v-else-if="busy">{{ t("strength.progressNote") }}</p>
      <p v-else-if="snapshot?.state==='done'">{{ t("strength.finished") }}</p>
    </div>
    <p v-if="!busy && !fault && eligible.length" class="strength-cost">
      {{ eligible.length===2 ? t("strength.costBoth",{black:planned(eligible[0])*profiles.length,white:planned(eligible[1])*profiles.length,both:(planned(eligible[0])+planned(eligible[1]))*profiles.length}) : t("strength.costOne",{one:planned(eligible[0])*profiles.length}) }}
      {{ t("strength.slow") }}
    </p>
  </section>
</template>
