<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue";
import { onWs, stateSynchronized } from "../../api";
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import type { Row } from "../review/recent";
import { rank,rankRange } from "../review/rank";
import { type Evidence, type Method, loadEvidence, summary } from "./levels";

const props=defineProps<{rows:Row[]}>();
defineEmits<{visit:[row:Row]}>();
const items=shallowRef<Evidence[]>([]);
const method=ref<Method>("calibrated");
const busy=ref(false);
const stale=ref(false);
const stats=computed(()=>summary(items.value,method.value));
const supported=computed(()=>props.rows[0]?.record.size===19);
const changed=ref(0);
const delta=computed(()=>{
  const value=stats.value.change ?? 0;
  const rounded=Math.round((Math.abs(value)+Number.EPSILON*13)*10)/10;
  return (rounded===0 ? "" : value>0 ? "+" : "−")+rounded.toFixed(1);
});
watch([()=>props.rows,stateSynchronized,changed],async ([rows,connected],_,cleanup)=>{
  items.value=[];
  stale.value=false;
  busy.value=false;
  if (!connected || !supported.value || !rows.length) return;
  const controller=new AbortController();
  cleanup(()=>controller.abort());
  busy.value=true;
  try {
    const data=await loadEvidence(rows,controller.signal);
    if (controller.signal.aborted || stale.value) return;
    items.value=data;
    const full=summary(data,"calibrated"),quick=summary(data,"quick");
    method.value=full.five.stats || !quick.five.stats ? "calibrated" : "quick";
  } catch {
    if (!controller.signal.aborted) stale.value=true;
  } finally {
    if (!controller.signal.aborted) busy.value=false;
  }
},{immediate:true});
const off=onWs(ev=>{
  const file = ev.type==="strength_progress" && ["done","invalidated"].includes(ev.state) ? ev.file :
    ev.type==="review_status" || ev.type==="review_done" || ev.type==="review_error" ? ev.job.file : null;
  if (ev.type==="engine_restarted" || file && props.rows.slice(0,15).some(r=>r.record.file===file))
    stale.value=true;
});
onBeforeUnmount(off);
</script>

<template>
  <section class="rank-history" aria-labelledby="level-title">
    <div class="g-line">
      <h3 id="level-title">{{t("level.title")}}</h3>
      <div v-if="supported && stateSynchronized && !stale && !busy"
        class="level-modes" role="group" aria-labelledby="level-title">
        <UiButton v-for="key in (['calibrated','quick'] as const)" :key="key" variant="choice"
          :data-level="key" :pressed="method===key" @click="method=key">{{t(`level.${key}`)}}</UiButton>
      </div>
    </div>
    <small v-if="!supported">{{t("level.size")}}</small>
    <small v-else-if="!stateSynchronized || busy" role="status">{{t("strength.checking")}}</small>
    <div class="g-line" v-else-if="stale" role="status">
      {{t("level.changed")}}
      <UiButton @click="changed++">{{t("study.refresh")}}</UiButton>
    </div>
    <template v-else>
      <div class="level-windows">
        <div v-for="w in [stats.five,stats.fifteen]" :key="w.count" :data-window="w.count">
          <b>{{ t("level.last",{n:w.count}) }}</b>
          <template v-if="w.stats">
            <strong>{{rank(w.stats.median)}}</strong>
            <small>{{t("level.spread",{range:rankRange(w.stats)})}}</small>
          </template>
          <small v-else>{{ w.mixed ? t("level.mixed") : t("level.short",{n:w.available,total:w.count}) }}</small>
        </div>
      </div>
      <p class="level-change" v-if="stats.change!==null">
        {{t("level.change",{before:rank(stats.previous!),delta})}}
      </p>
      <small v-else>{{stats.tied ? t("level.sameDay") : stats.ten.mixed ? t("level.mixed") : t("level.needTen")}}</small>
      <small>{{ method==="quick" ? t("level.quickInfo") : t("level.humanInfo",{title:t("strength.title")}) }}</small>
      <small>{{t("level.note")}}</small>
      <details class="level-evidence" :key="method">
        <summary>{{t("level.source",{n:items.length})}}</summary>
        <div class="g-line g-row" v-for="item in items" :key="item.row.record.file">
          <UiButton @click="$emit('visit',item.row)">{{item.row.record.date}} · {{t(item.row.side===1?"stone.black":"stone.white")}}</UiButton>
          <span>{{item.row.record.file}}</span>
          <b v-if="item[method]">{{rank(item[method]!.center)}} · {{t("fox.sample",{n:item[method]!.moves})}}</b>
          <small v-else>{{item.failed?t("level.failed"):t("level.missing")}}</small>
        </div>
      </details>
    </template>
  </section>
</template>
<style scoped>
.rank-history { margin:14px 0; padding:13px 15px 3px; background:#eaf4f1; border:1px solid #c4dfd7; border-radius:12px }
.rank-history h3 { margin:0 auto 0 0; font-size:17px }
.level-windows { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(185px,100%),1fr)); gap:10px; margin:11px 0 }
.level-windows div { background:var(--paper); border-radius:8px; padding:10px 12px }
.level-windows strong { display:block; font-size:24px; color:var(--jade) }
.level-change,.level-evidence summary { font-weight:600; color:var(--jade) }
.level-evidence .g-row { font-size:13px }
.level-modes { display:flex; flex-wrap:wrap; gap:4px }
.level-modes button { font-size:13px; min-height:38px; padding:6px 10px; border-radius:7px; color:var(--jade); background:var(--paper); border:1px solid var(--panel-edge) }
.level-modes button[aria-pressed=true] { background:var(--jade); color:white; font-weight:600; border-color:var(--jade) }
.level-modes button:hover { border-color:var(--jade) }
</style>
