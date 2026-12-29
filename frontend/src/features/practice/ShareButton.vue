<script setup lang="ts">
import { ref, shallowRef, watch } from "vue";
import type { RecordDetail, VariationMove } from "../../types";
import { drawCard } from "./card";
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
const props=defineProps<{record:RecordDetail; n:number; line?:VariationMove[]; id:string}>();
const panel = ref<HTMLDialogElement>();
const canvas = ref<HTMLCanvasElement>();
const snapshot = shallowRef<{record:RecordDetail;n:number;line:VariationMove[]}>();
const question = ref("");
const include = ref(false);
const error = ref(false);
function preview(){
  const data=snapshot.value;
  if (!data || !canvas.value) return;
  error.value=false;
  try { drawCard(canvas.value,data.record,data.n,question.value,include.value?data.line:[]); }
  catch { error.value=true; }
}
watch([question,include],preview,{flush:"post"});
function open(){
  question.value="";
  include.value=false;
  snapshot.value={record:props.record,n:props.n,line:props.line?.slice() ?? []};
  panel.value?.showModal();
  preview();
}
function save(){
  const source = snapshot.value;
  canvas.value?.toBlob(blob=>{
    if (!panel.value?.open || snapshot.value !== source) return;
    if (!blob) {error.value=true;return;}
    const url=URL.createObjectURL(blob);
    const a=document.createElement("a");
    a.download="IfGo-position.png";
    a.href=url;
    try { a.click(); } finally { setTimeout(()=>URL.revokeObjectURL(url),30000); }
  },"image/png");
}
</script>
<template>
  <UiButton :id="id" @click="open">{{ t("share.title") }}</UiButton>
  <dialog class="share-panel" ref="panel" @keydown.stop @cancel.stop @close="snapshot=undefined" :aria-label="t('share.title')">
    <div class="share-grid">
      <canvas ref="canvas" :aria-label="t('share.preview')" />
      <section>
        <h2>{{ t("share.title") }}</h2>
        <label>{{ t("share.question") }}
          <input maxlength="54" :placeholder="t('share.ask')" v-model="question" />
        </label>
        <label v-if="snapshot?.line.length"><input type="checkbox" v-model="include" />
          {{ t("share.steps",{n:snapshot.line.length}) }}
        </label>
        <p>{{ t("share.privacy") }}</p>
        <p v-if="error" role="alert">{{ t("share.error") }}</p>
        <UiButton variant="primary" class="save-card" @click="save" :disabled="error">{{ t("share.save") }}</UiButton>
        <UiButton class="close-card" @click="panel?.close()">{{ t("study.close") }}</UiButton>
      </section>
    </div>
  </dialog>
</template>
<style>
dialog.share-panel { width:min(92vw,850px); max-height:90dvh; margin:auto; padding:clamp(12px,3vw,30px); border:1px solid var(--panel-edge); background:#fffcf6; color:#204035; border-radius:15px; overflow:auto }
.share-panel::backdrop { background:#081f1ab8 }
.share-grid { display:grid; align-items:center; grid-template-columns:1.3fr 1fr; gap:24px; line-height:1.55; font-size:14px }
.share-grid canvas { display:block; width:100%; height:auto; box-shadow:0 5px 12px #473c2620; border-radius:4px }
.share-grid input:not([type=checkbox]) { width:100%; display:block; padding:10px; margin:5px 0 12px; border:1px solid #b2bdb3; background:white; font:inherit; border-radius:7px }
.share-grid .btn { margin:3px; min-height:42px }
@media(max-width:680px) { .share-grid { grid-template-columns:minmax(0,1fr); gap:5px } .share-grid canvas { width:min(100%,270px); margin:auto } }
</style>
