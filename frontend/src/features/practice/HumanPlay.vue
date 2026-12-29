<script setup lang="ts">
import {computed,onBeforeUnmount,ref,shallowRef} from "vue";
import {command,onWs,ApiError} from "../../api";
import {errText,t} from "../../i18n";
import type {components} from "../../generated/api";
import type {BodyOf,VariationMove} from "../../types";
import UiButton from "../../ui/UiButton.vue";
import {pointLabel,type Feedback} from "./feedback";

type Input=BodyOf<"/api/review/alternative">;
type Comparison=components["schemas"]["HumanComparison"];
const props=defineProps<{request:Omit<Input,"reference">;feedback:Feedback;preview:(m?:VariationMove)=>void;visible:boolean}>();
const labels:Input["reference"][]=["20k","15k","10k","5k","1k","1d","2d","3d","4d","5d","6d","7d","8d","9d"];
const reference=ref<Input["reference"]>("10k");
const target=computed(()=>labels[Math.min(labels.length-1,labels.indexOf(reference.value)+2)]);
const result=shallowRef<Comparison>();
const candidate=computed(()=>result.value?.candidate);
const busy=ref(false);
const error=ref("");
let job:AbortController|undefined;
function reset(){
  job?.abort();
  job=undefined;
  if(props.visible) props.preview();
  busy.value=false;
  result.value=undefined;
  error.value="";
}
const off=onWs(event=>{
  if(event.type==="engine_restarted" || ("job" in event && event.job.file===props.request.file)){
    const active=busy.value || !!result.value;
    reset();
    if(active)error.value=t("human.invalid");
  }
});
onBeforeUnmount(()=>{job?.abort();off();});
function signed(x:number){
  const n=Math.round(x*10)/10;
  return (n>0?"+":"")+n.toFixed(1);
}
const difference=computed(()=>{
  const after=props.feedback.played.estimate,alt=candidate.value?.estimate;
  if(after?.winrate_black==null || after?.score_lead_black==null || !alt)return;
  const sign=props.feedback.color===1?1:-1;
  return {points:signed(sign*(alt.score_lead_black-after.score_lead_black)),
    win:signed(100*sign*(alt.winrate_black-after.winrate_black))};
});
async function compare(){
  reset();
  const controller=job=new AbortController();
  busy.value=true;
  try{
    const reply=await command("/api/review/alternative",{...props.request,reference:reference.value},controller.signal);
    if(job!==controller)return;
    const c=reply.candidate;
    if(reply.reference!==reference.value || reply.higher!==target.value ||
       (c && (c.move.color!==props.feedback.color || c.move.point==null ||
       c.move.point===props.feedback.played.point || c.move.point>=props.feedback.size**2 ||
       c.lower_rate>=c.higher_rate))) throw new ApiError("practice.unavailable",{});
    result.value=reply;
  }catch(e){if(job===controller)error.value=errText(e);}
  finally{if(job===controller)busy.value=false;}
}
</script>
<template>
  <details class="human-play" @toggle="!($event.target as HTMLDetailsElement).open && reset()">
    <summary>{{t("human.title")}}</summary>
    <p>{{t("human.note")}}</p>
    <label>{{t("human.base")}}
      <select v-model="reference" @change="reset" id="human-base">
        <option v-for="v in labels.slice(0,-1)" :key="v" :value="v">{{v.toUpperCase()}}</option>
      </select>
    </label>
    <UiButton id="human-query" :disabled="busy" @click="compare">{{t("human.query",{rank:target.toUpperCase()})}}</UiButton>
    <p role="status" v-if="busy">{{t("study.working")}}</p>
    <p role="alert" v-else-if="error">{{error}}</p>
    <template v-else-if="candidate">
      <p id="human-pick">{{t("human.pick",{p:pointLabel(candidate.move.point,feedback.size),
        low:reference.toUpperCase(),a:(candidate.lower_rate*100).toFixed(2),high:target.toUpperCase(),b:(candidate.higher_rate*100).toFixed(2)})}}</p>
      <strong>{{difference?t("human.delta",difference):t("human.missing")}}</strong>
      <UiButton id="human-preview" :pressed="visible" @click="preview(visible?undefined:candidate.move)">
        {{t(visible?"human.hide":"human.view")}}
      </UiButton>
    </template>
    <p v-else-if="result">{{t("human.none")}}</p>
  </details>
</template>
<style>
.human-play { margin:9px 0; border-block:1px solid var(--panel-edge); padding:10px 0; font-size:14px; line-height:1.55 }
.human-play summary { cursor:pointer; color:var(--jade); font-weight:660 }
.human-play select { padding:7px; font:inherit; background:white; border:1px solid var(--panel-edge); border-radius:6px; margin:6px }
.human-play strong { display:block; margin:6px 0 }
.human-play [role=alert] {color:var(--red)}
</style>
