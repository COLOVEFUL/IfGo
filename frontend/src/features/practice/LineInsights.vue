<script setup lang="ts">
import { computed } from "vue";
import type { VariationMove } from "../../types";
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import { pointLabel, type Feedback } from "./feedback";

const props=defineProps<{feedback:Feedback;n:number;source:string;
  line:{moves:VariationMove[];index:number;jump:(i:number)=>void} }>();
const reasoning=computed(()=>{
  const f=props.feedback, best=f.best.estimate, actual=f.played.estimate;
  if (best?.winrate_black==null || actual?.winrate_black==null ||
    best.score_lead_black==null || actual.score_lead_black==null) return t("insight.unknown");
  const sign=f.color===1?1:-1;
  const percent=(x:number)=>((sign===1?x:1-x)*100).toFixed(1)+"%";
  const loss=Math.max(0,(best.score_lead_black-actual.score_lead_black)*sign);
  const win=Math.max(0,(best.winrate_black-actual.winrate_black)*100*sign);
  const fact=t("insight.fact",{n:props.n,side:t(sign===1?"stone.black":"stone.white"),
    before:percent(f.before),played:pointLabel(f.played.point,f.size),
    after:percent(actual.winrate_black),best:pointLabel(f.best.point,f.size),top:percent(best.winrate_black)});
  if (f.played.point===f.best.point) return fact+" "+t("insight.match");
  return fact+" "+t("insight.compare",{loss:loss.toFixed(1),win:win.toFixed(1)});
});
function note(m:VariationMove,i:number) {
  const side=t(m.color===1?"stone.black":"stone.white");
  const move=pointLabel(m.point,props.feedback.size);
  const prev=i>0 ? props.line.moves[i-1].point : null;
  const n=props.feedback.size;
  const contact=m.point!==null && prev!==null &&
    Math.abs(m.point%n-prev%n)+Math.abs(Math.floor(m.point/n)-Math.floor(prev/n))===1;
  return [i+1,side,move,m.captured.length?t("insight.capture",{n:m.captured.length}):
    contact?t("insight.contact"):""].filter(Boolean).join(" · ");
}
</script>
<template>
  <details class="line-insight">
    <summary>{{ t("insight.title") }}</summary>
    <p>{{ reasoning }}</p>
    <small>{{ source }} · {{ t("insight.how") }}</small>
    <nav v-if="line.moves.length" :aria-label="t('insight.title')">
      <UiButton v-for="(m,i) in line.moves" :key="i" :pressed="line.index===i+1"
        @click="line.jump(i+1)">{{ note(m,i) }}</UiButton>
    </nav>
  </details>
</template>
<style>
.line-insight { margin:8px 0; padding:9px 12px; text-align:left; background:#eaf2ea; border-radius:8px; line-height:1.6; font-size:14px; color:#214d40 }
.line-insight summary { cursor:pointer; font-weight:650 }
.line-insight p { margin:8px 0 }
.line-insight nav { display:flex; gap:5px; flex-wrap:wrap; margin-top:8px }
</style>
