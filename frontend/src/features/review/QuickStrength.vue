<script setup lang="ts">
import { ref, shallowRef, onBeforeUnmount } from "vue";
import { rank,rankRange,validBand } from "./rank";
import { api } from "../../api";
import type { RecordDetail } from "../../types";
import type { components } from "../../generated/api";
import { t, errText } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
const props=defineProps<{record:RecordDetail}>();
const data=shallowRef<components["schemas"]["FoxReference"]>();
const error=ref("");
const busy=ref(false);
let task:AbortController|undefined;
onBeforeUnmount(()=>task?.abort());
async function load(){
  task?.abort();
  const {signal}=task=new AbortController();
  const record=props.record;
  const query=new URLSearchParams({file:record.file,record_version:record.record_version});
  error.value="";
  busy.value=true;
  data.value=undefined;
  try {
    const result=await api<components["schemas"]["FoxReference"]>("/api/review/quick-strength?"+query,undefined,signal);
    if (!signal.aborted && result.record_version===props.record.record_version) data.value=result;
  } catch (e) { if (!signal.aborted) error.value=errText(e); }
  finally { if (!signal.aborted) busy.value=false; }
}
function toggle(e:Event) {
  if ((e.target as HTMLDetailsElement).open) void load();
  else { task?.abort(); data.value=undefined; }
}
</script>
<template>
  <details class="quick-fox" @toggle="toggle">
    <summary id="quick-strength">{{ t("fox.title") }}</summary>
    <p v-if="error" role="alert">{{ error }} <UiButton @click="load">{{ t("study.refresh") }}</UiButton></p>
    <p v-else-if="busy" role="status">{{ t("study.working") }}</p>
    <template v-else-if="data">
      <div class="quick-sides">
        <p v-for="s in data.sides" :key="s.color">
          {{ t(s.color===1?"stone.black":"stone.white") }} ·
          <template v-if="s.status==='ok' && validBand(s.rating)">
            <strong>{{ rank(s.rating.center) }}</strong> · {{ t("fox.sample",{n:s.moves}) }}
            <br>{{t("strength.band",{range:rankRange(s.rating)})}}
          </template>
          <span v-else>{{ t(s.status==="ai"?"fox.ai":s.status==="short"?"fox.short":"fox.unsupported") }}</span>
        </p>
      </div>
      <p>{{ t("fox.about") }}</p>
      <p>{{ t("fox.metrics") }}</p>
    </template>
  </details>
</template>
<style>
.quick-fox { background:#edf3eb; color:#21473e; margin:6px 0 10px; padding:10px 14px; font-size:14px; border-radius:10px; line-height:1.55 }
.quick-fox summary { cursor:pointer; font-weight:650 }
.quick-fox p { margin:6px 0 }
.quick-sides { display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap }
.quick-sides strong { font-size:18px }
</style>
