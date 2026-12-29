<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,shallowRef} from "vue";
import {t,errText} from "../../i18n";
import {command,ApiError} from "../../api";
import {GoBoard} from "../../board";
import {replay} from "../../domain/replay";
import {analysisSource} from "../../model-label";
import {assessMove} from "../../move-grade";
import type {MoveEstimate,RecordDetail} from "../../types";
import {keyMoves,type KeyMove} from "../../key-moves";
import {feedbackMarks,pointLabel,type Feedback} from "../practice/feedback";
import ComparisonTable from "../practice/ComparisonTable.vue";
import Impact from "../practice/Impact.vue";
import UiButton from "../../ui/UiButton.vue";
import {entry,readRecord} from "./archive";
import type {Pattern} from "./patterns";
const props=defineProps<{group:Pattern}>();
defineEmits<{back:[]}>();
const tasks=props.group.cases.slice(0,10);
const at=ref(0);
const done=computed(()=>at.value===tasks.length);
const active=shallowRef<{record:RecordDetail;move:KeyMove}>();
const reply=shallowRef<Feedback>();
const busy=ref(false);
const failed=ref(false);
const issue=ref("");
const canvas=ref<HTMLCanvasElement>();
const cursor=ref(0);
const totals=ref({scored:0,good:0,skipped:0,shown:0,unscored:0});
const source=computed(()=>{
  const data=active.value?.record.analysis;
  return data?analysisSource(data.model,data.visits):"";
});
const life=new AbortController();
let board:GoBoard|undefined;
function dispose(){board?.dispose();board=undefined;}
onBeforeUnmount(()=>{life.abort();dispose();});
async function begin(){
  dispose();
  active.value=reply.value=undefined;
  issue.value="";
  failed.value=false;
  if(done.value)return;
  busy.value=true;
  const task=tasks[at.value];
  try{
    const record=await readRecord(entry(task.row),life.signal);
    const move=keyMoves(record,record.analysis,task.row.side,true).find(x=>x.n===task.move.n);
    if(!move)throw new ApiError("record.stale",{});
    active.value={record,move};
    await nextTick();
    if(!canvas.value || life.signal.aborted)return;
    const grid=new Int8Array(record.size**2);
    replay(grid,record,move.n-1);
    board=new GoBoard(canvas.value,{onPlay:p=>void answer(p)});
    board.mode="review";
    board.setSize(record.size);
    board.setHistory(record.moves,move.n-1);
    board.setPosition(grid,record.moves[move.n-2]?.point ?? null,move.color);
    board.clickableColor=move.color;
    cursor.value=Math.floor(grid.length/2);
    canvas.value.focus({preventScroll:true});
    document.getElementById("dialog")?.scrollTo(0,0);
  }catch(e){failed.value=true;issue.value=errText(e);}
  finally{busy.value=false;}
}
function advance(){
  if(busy.value||done.value)return;
  if(!reply.value)totals.value.skipped++;
  at.value++;
  void begin();
}
const pair=(v:MoveEstimate):[number,number]=>[v.winrate_black!,v.score_lead_black!];
async function answer(point?:number|null){
  if(!active.value || busy.value || reply.value || failed.value)return;
  busy.value=true;
  issue.value="";
  const {record,move}=active.value;
  const best=move.before.best!, data=record.analysis!;
  try{
    // 揭晓同样要重放真实历史并校验一选，实战点只读缓存，不计作本次选择。
    const checked=await command("/api/review/practice",{
      file:record.file,record_version:record.record_version,n:move.n,point:point===undefined?move.point:point,model:data.model!,
      backend:data.backend!,visits:data.visits!,fingerprint:data.fingerprint,
      basis:{point:best.point,before:pair(move.before),best:pair(best),after:pair(move.after)}
    },life.signal);
    const result=point===undefined?undefined:checked;
    await readRecord(entry(tasks[at.value].row),life.signal);
    if(life.signal.aborted)return;
    if(result && (result.move.point!==point||result.move.color!==move.color))throw new ApiError("record.stale",{});
    const grade=result?.estimate && assessMove(move.before,result.estimate,result.move.point,move.color);
    reply.value={size:record.size,color:move.color,before:move.before.winrate_black!,
      played:{point:move.point,estimate:move.after,loss:move.result.pointLoss},
      best:{point:best.point,estimate:best},mine:result?{point:result.move.point,
      estimate:result.estimate,grade:grade?.grade,loss:grade?.pointLoss}:undefined};
    if(!result)totals.value.shown++;
    else if(!grade)totals.value.unscored++;
    else{
      totals.value.scored++;
      if(grade.grade==="preferred"||grade.grade==="good")totals.value.good++;
    }
    if(board){board.clickableColor=null;board.setComparison(feedbackMarks(reply.value));}
  }catch(e){
    failed.value=e instanceof ApiError && ["record.stale","strength.stale","record.not_found","review.stale","practice.unavailable"].includes(e.code);
    issue.value=errText(e);
  }finally{busy.value=false;}
}
function key(e:KeyboardEvent){
  if(!active.value||busy.value||failed.value||reply.value)return;
  const size=active.value.record.size,p=cursor.value;
  if(e.key==="Enter"||e.key===" ")void answer(p);
  else if(e.key==="ArrowLeft" && p%size)cursor.value--;
  else if(e.key==="ArrowRight" && p%size<size-1)cursor.value++;
  else if(e.key==="ArrowUp" && p>=size)cursor.value-=size;
  else if(e.key==="ArrowDown" && p+size<size**2)cursor.value+=size;
  else return;
  e.preventDefault();
  board?.setComparison(new Map([[cursor.value,{label:"＋",kind:"mine"}]]));
}
onMounted(begin);
</script>
<template>
 <section class="target-session">
   <header class="g-line">
     <h2>{{done?t("batch.wrap"):t("batch.step",{n:at+1,total:tasks.length})}}</h2>
     <UiButton id="target-back" @click="$emit('back')">{{t("growth.title")}}</UiButton>
   </header>
   <p>{{t(`patterns.${group.key}`)}} · {{t("target.help")}}</p>
   <p v-if="issue" role="alert">{{issue}}</p>
   <p v-if="done" id="target-summary">{{t("target.summary",totals)}}</p>
   <template v-else>
     <div v-if="active" class="target-grid">
       <div class="target-square"><canvas tabindex="0" data-dialog-keys="answer" id="target-board" ref="canvas" @keydown.stop="key"
          :aria-label="t('target.board',{point:pointLabel(cursor,active.record.size)})"/></div>
       <div>
         <strong>{{t("strength.before",{n:active.move.n,side:t(active.move.color===1?"stone.black":"stone.white")})}}</strong>
         <template v-if="reply">
           <Impact :feedback="reply" :source="source" :status="reply.mine&&!reply.mine.grade?t('study.no_score'):undefined"/>
           <ComparisonTable :feedback="reply" :source="source"/>
           <small>{{active.record.file}}</small>
         </template>
         <div v-else-if="!failed" class="g-line">
           <UiButton :disabled="busy" @click="answer(null)" id="target-pass">{{t("play.pass")}}</UiButton>
           <UiButton :disabled="busy" @click="answer()" id="target-reveal">{{t("study.reveal")}}</UiButton>
         </div>
         <UiButton v-if="reply" variant="primary" id="target-next" @click="advance">{{t(at+1===tasks.length?"batch.wrap":"practice.next")}}</UiButton>
       </div>
     </div>
     <p v-if="busy" role="status">{{t("study.working")}}</p>
     <UiButton v-if="!reply" id="target-skip" :disabled="busy" @click="advance">{{t("batch.skip")}}</UiButton>
   </template>
 </section>
</template>
<style>
.target-grid { display:grid; grid-template-columns:minmax(0,1fr) minmax(250px,.86fr);gap:16px;align-items:center;margin-bottom:10px }
.target-square { width:100%; aspect-ratio:1; min-width:0; align-self:start }
#target-board {display:block;width:100%;aspect-ratio:1;touch-action:none;border-radius:6px}
.target-session .btn {margin:5px 0}
#target-summary { padding:20px; background:#eef4ed;border-radius:8px }
@media(max-width:680px){.target-grid {grid-template-columns:minmax(0,1fr)}}
</style>
