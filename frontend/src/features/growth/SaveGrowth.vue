<script setup lang="ts">
import {computed, onBeforeUnmount, ref} from "vue";
import {t,errText} from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import {showDialog} from "../../ui/dialog";
import {compareRecent,type Selection} from "../review/recent";
import type {DeskModel} from "../../screens/menu";
import GrowthDialog from "./GrowthDialog.vue";
import {readBook,changeBook,entry} from "./archive";
const props=defineProps<{selected: Selection[];desk:DeskModel;resume:()=>void}>();
const candidates=computed(()=>compareRecent(props.selected,Infinity).sets.flatMap(g=>g.rows.map(entry)));
const mode=ref<"idle"|"confirm"|"saving"|"done">("idle");
const error=ref("");
const life=new AbortController();
onBeforeUnmount(()=>life.abort());
const revision=ref("");
async function act(){
  const confirm=mode.value==="confirm";
  mode.value="saving";
  error.value="";
  try{
    if(!confirm){
      revision.value=(await readBook(life.signal)).revision;
      mode.value="confirm";
      return;
    }
    await changeBook(revision.value,"add",candidates.value,life.signal);
    mode.value="done";
  }catch(e){mode.value="idle";error.value=errText(e);}
}
</script>
<template>
  <div v-if="candidates.length" class="growth-save">
    <div v-if="mode==='confirm'">
      <p>{{t("growth.consent",{n:candidates.length})}}</p>
      <UiButton id="growth-cancel" @click="mode='idle'">{{t("study.cancel")}}</UiButton>
      <UiButton variant="primary" id="growth-confirm" @click="act">{{t("growth.confirm")}}</UiButton>
    </div>
    <UiButton v-else-if="mode==='done'" id="growth-view" variant="primary" @click="showDialog(GrowthDialog,{desk,resume})">
      {{t("growth.saved")}}
    </UiButton>
    <UiButton v-else id="growth-add" :disabled="mode==='saving'" @click="act">
      {{t("growth.add",{n:candidates.length})}}
    </UiButton>
    <p role="alert" v-if="error">{{error}}</p>
  </div>
</template>
<style>
.growth-save { margin:10px 0; background:#eff4ed; border-radius:10px; padding:10px }
.growth-save .btn + .btn { margin-inline-start:8px }
</style>
