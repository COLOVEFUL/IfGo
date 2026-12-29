<script setup lang="ts">
import {computed,ref,watch} from "vue";
import {t} from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import type {Row} from "../review/recent";
import {diagnose,type Pattern,type PatternKey} from "./patterns";
const props=defineProps<{rows:Row[]}>();
defineEmits<{ train:[group:Pattern];visit:[row:Row,n:number,practice:boolean] }>();
const groups=computed(()=>diagnose(props.rows));
const filter=ref<PatternKey>();
watch(()=>props.rows,()=>{filter.value=undefined;});
const current=computed(()=>groups.value.find(g=>g.key===filter.value) ?? groups.value[0]);
</script>
<template>
<section class="g-patterns">
  <h3>{{t("patterns.title")}}</h3>
  <p v-if="!current">{{t(rows.length<5?"patterns.few":"patterns.none")}}</p>
  <template v-else>
    <div class="g-line">
      <UiButton v-for="g in groups" :key="g.key" :data-pattern="g.key" variant="toggle"
         :pressed="current.key===g.key" @click="filter=g.key">
        {{ t(`patterns.${g.key}`) }} · {{g.cases.length}} / {{g.total}}
      </UiButton>
    </div>
    <p>{{t(current.key==="closing"?"patterns.tail":"patterns.stage",{n:current.cases.length,total:current.total})}}</p>
    <small>{{t("patterns.rule")}}</small>
    <UiButton variant="primary" id="target-begin" @click="$emit('train',current)">
      {{t("target.begin",{n:Math.min(10,current.cases.length)})}}
    </UiButton>
    <details class="pattern-evidence">
      <summary>{{t("patterns.view",{n:current.cases.length})}}</summary>
      <div class="g-line g-row" v-for="{row,move} in current.cases" :key="row.record.file">
        <span>{{row.record.date}} · {{row.record.file}}
          <small>{{ t("patterns.loss",{side:t(row.side===1?"stone.black":"stone.white"),n:move.n,x:move.result.pointLoss.toFixed(2)}) }}</small>
          <small v-if="current.key==='closing' && row.windows">{{t("recent.windows",{a:row.windows[0].toFixed(2),b:row.windows[1].toFixed(2)})}}</small>
        </span>
        <UiButton @click="$emit('visit',row,move.n,false)">{{t("strength.jump")}}</UiButton>
        <UiButton @click="$emit('visit',row,move.n,true)">{{t("practice.retry_move")}}</UiButton>
      </div>
    </details>
  </template>
</section>
</template>
<style>
.g-patterns { margin:16px 0; padding:12px 0; border-block:1px solid var(--panel-edge) }
.g-patterns .btn { font-variant-numeric:tabular-nums }
</style>
