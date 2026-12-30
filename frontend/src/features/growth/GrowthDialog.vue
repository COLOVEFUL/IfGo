<script setup lang="ts">
import {computed,ref,shallowRef,onMounted,onBeforeUnmount} from "vue";
import { t,errText } from "../../i18n";
import {closeDialog} from "../../ui/dialog";
import UiButton from "../../ui/UiButton.vue";
import {isScreen,showScreen} from "../../app/ports";
import {analysisSource} from "../../model-label";
import {type Row,compareRecent} from "../review/recent";
import {readBook,buildHistory,changeBook,entry,readRecord,type Book} from "./archive";
import type {DeskModel} from "../../screens/menu";
import {percentile,type Pattern} from "./patterns";
import Training from "./Training.vue";
import StudyClock from "../study/StudyClock.vue";
import Patterns from "./Patterns.vue";
import RankHistory from "./RankHistory.vue";
import TrendChart from "./TrendChart.vue";

defineProps<{desk:DeskModel;resume:()=>void}>();
const training=shallowRef<Pattern>();
function start(group:Pattern){
  training.value=group;
  document.getElementById("dialog")?.scrollTo(0,0);
}
const result=shallowRef(compareRecent([]));
const book=shallowRef<Book>();
const loading=ref(false);
const count=ref(0);
const problem=ref("");
const index=ref(0);
const pending=ref("");
const selected=ref("");
const life=new AbortController();
onBeforeUnmount(()=>life.abort());
const group=computed(()=>result.value.sets[index.value]);
const rows=computed(()=>group.value?.rows ?? []);
const focus=computed(()=>rows.value.find(r=>r.record.file===selected.value) ?? rows.value[0]);
const placement=computed(()=>focus.value && percentile(rows.value,focus.value));
function choose(i:number){index.value=i;selected.value="";pending.value="";}
function title(row:Row) {
  return [t("board.lines",{n:row.record.size}),t(row.opponent==="ai"?"recent.ai":"recent.human"),
      row.rank,t(`recent.${row.mode}`),row.record.conditions?.origin || t("level.unknown"),row.record.conditions?.rule].filter(Boolean).join(" · ");
}
async function run(work:()=>Promise<void>){
  if(loading.value) return;
  loading.value=true;
  problem.value="";
  try{await work();}
  catch(e){problem.value=errText(e);}
  finally{loading.value=false;}
}
function load(action:"remove"|"clear"|null=null){
  const file=pending.value;
  pending.value="";
  return run(async()=>{
    let data;
    if(action && book.value){
      const entries=action==="remove"?book.value.entries.filter(x=>x.file===file):[];
      data=await changeBook(book.value.revision,action,entries,life.signal);
    } else data=await readBook(life.signal);
    book.value=data;
    result.value=compareRecent([]);
    count.value=0;
    choose(0);
    result.value=await buildHistory(data.entries,life.signal,n=>count.value=n);
  });
}
function visit(row:Row,n:number,practice=false){
  return run(async()=>{
    const saved=entry(row);
    await readRecord(saved,life.signal);
    if(life.signal.aborted || !isScreen("menu"))return;
    const params={file:saved.file,version:saved.version,analysis:saved.analysis};
    closeDialog();
    window.dispatchEvent(new CustomEvent("open-review",{detail:practice?
      {...params,first:true,side:row.side,target:n}:{...params,recent:true,moves:n}}));
    showScreen("review");
  });
}
onMounted(()=>load());
</script>
<template>
  <section class="growth-view">
    <StudyClock v-if="(desk.game && !desk.game.takeover) || desk.session?.paused" :model="desk" :resume="resume" />
    <Training v-if="training" :group="training" @back="training=undefined" />
    <template v-else>
    <header class="g-line">
      <h2>{{t("growth.title")}}</h2>
      <UiButton :disabled="loading" id="growth-refresh" @click="load()">{{t("study.refresh")}}</UiButton>
      <UiButton id="dlg-close" @click="closeDialog">{{t("study.close")}}</UiButton>
    </header>
    <p role="alert" v-if="problem">{{problem}}</p>
    <p role="status" v-if="loading">{{t("growth.read",{n:count,total:book?.entries.length ?? 0})}}</p>
    <template v-else-if="book">
      <p v-if="!book.entries.length" id="growth-empty">{{ t("growth.empty",{title:t("recent.title")}) }}</p>
      <template v-else>
        <p>{{ t("growth.how",{n:book.entries.length}) }}</p>
        <label v-if="result.sets.length>1">{{t("growth.group")}}
          <select id="growth-group" :value="index" @change="choose(Number(($event.target as HTMLSelectElement).value))">
            <option v-for="(set,i) in result.sets" :value="i" :key="i">{{i+1}} · {{title(set.rows[0])}} · {{set.rows.length}}</option>
          </select>
        </label>
        <section v-if="focus" class="growth-summary">
          <h3>{{ title(focus) }} · {{t("recent.group",{n:rows.length})}}</h3>
          <small>{{ t("recent.conditions",{h:focus.record.conditions!.handicap,k:focus.record.komi,
            main:focus.record.conditions!.main||"—",overtime:focus.record.conditions!.overtime||"—"}) }}
            · {{analysisSource(focus.record.analysis!.model,focus.record.analysis!.visits)}} · {{focus.record.analysis!.backend}} · {{focus.record.analysis!.fingerprint?.slice(0,8)}}</small>
          <RankHistory :rows="rows" @visit="visit($event,0)" />
          <TrendChart :rows="rows" :selected="focus.record.file" @choose="selected=$event"/>
          <div class="g-line growth-focus">
            <div><strong>{{focus.record.date}} · {{t(focus.side===1?"stone.black":"stone.white")}}</strong>
              <small>{{focus.record.file}}</small>
              {{t("recent.loss",{n:focus.rated,x:focus.loss.toFixed(2)})}}</div>
            <UiButton @click="visit(focus,focus.target ?? 0)">{{t("strength.jump")}}</UiButton>
            <UiButton v-if="focus.target" variant="primary" @click="visit(focus,focus.target,true)">{{t("practice.retry_move")}} {{focus.target}}</UiButton>
          </div>
          <div class="growth-percentile" :key="focus.record.file">
            <template v-if="placement">
              <strong>{{t("percent.result",{p:placement.percent,better:placement.better,n:placement.n})}}</strong>
              <details>
                <summary>{{t("percent.source")}}</summary>
                <p>{{t("percent.rule")}}</p>
                <small v-for="r in placement.earlier" :key="r.record.file">
                  {{r.record.date}} · {{r.record.file}} · {{t("recent.loss",{x:r.loss.toFixed(2),n:r.rated})}}
                </small>
              </details>
            </template>
            <small v-else>{{t("percent.few")}}</small>
          </div>
          <p v-if="group.summary">{{t("recent.median",{m:group.summary.median.toFixed(2),low:group.summary.low.toFixed(2),high:group.summary.high.toFixed(2)})}}</p>
        </section>
        <Patterns v-if="rows.length" :rows="rows" @visit="visit" @train="start" />
        <details open class="growth-list">
          <summary>{{t("growth.records",{n:rows.length})}}</summary>
          <div v-for="row in rows" :key="row.record.file" class="g-line g-row">
            <UiButton @click="selected=row.record.file" :pressed="row.record.file===focus?.record.file">{{row.record.date}} · {{row.loss.toFixed(2)}}</UiButton>
            <span>{{row.record.file}}</span>
            <UiButton class="growth-remove" @click="pending=row.record.file">{{t("recent.remove")}}</UiButton>
          </div>
        </details>
        <div v-for="x in result.excluded" :key="x.file" class="g-line g-row">
          <span>{{x.file}} · {{t(`recent.${x.reason}`)}}</span>
          <UiButton @click="pending=x.file">{{t("recent.remove")}}</UiButton>
        </div>
        <footer class="g-line" :class="{confirming:!!pending}">
          <UiButton v-if="!pending" id="growth-clear" @click="pending='*'">{{t("growth.clear")}}</UiButton>
          <template v-else>
            <span>{{t("growth.sure",{file:pending==='*'?t("growth.all"):pending})}}</span>
            <UiButton @click="pending=''">{{t("study.cancel")}}</UiButton>
            <UiButton variant="danger" id="growth-delete" @click="load(pending==='*'?'clear':'remove')">{{t("growth.remove")}}</UiButton>
          </template>
        </footer>
      </template>
    </template>
    </template>
  </section>
</template>
<style>
#dialog:has(.growth-view) { width:min(95vw,840px) }
.growth-view { font-variant-numeric:tabular-nums; overflow-wrap:anywhere; line-height:1.5; color:var(--ink) }
.growth-view h2,.growth-view h3,.growth-view p { margin:10px 0 }
.growth-view h2,.growth-view .g-row span,.growth-focus>div { flex:1 1 156px }
.growth-view small { color:var(--ink-dim); display:block }
.growth-view [role=alert] {color:var(--red)}
.growth-view select { max-width:100%; margin:6px; font:inherit; min-height:38px }
.g-line { display:flex; align-items:center; flex-wrap:wrap; gap:8px }
.g-row,.growth-view footer { padding:9px 0; border-top:1px solid var(--panel-edge) }
.growth-percentile { margin:6px 0; padding:12px; border-inline-start:3px solid #a86b2c; background:#fbf3e5 }
.growth-focus { padding:8px 0; color:var(--jade) }
.growth-view summary { cursor:pointer; font-weight:600; padding:12px 0 }
.growth-view footer { padding:10px 0 }
.growth-view footer.confirming { position:sticky; bottom:0; background:#fffdf8; padding:10px; border-radius:8px; box-shadow:0 -4px 16px #253a3215 }
.growth-view .btn {min-height:40px;max-width:100%}
</style>
