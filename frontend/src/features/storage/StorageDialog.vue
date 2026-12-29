<script setup lang="ts">
import { nextTick, ref, shallowRef, onBeforeUnmount, onMounted } from "vue";
import { api, ApiError, command } from "../../api";
import { t, errText } from "../../i18n";
import type { components } from "../../generated/api";
import { closeDialog } from "../../ui/dialog";
import UiButton from "../../ui/UiButton.vue";
import { exportPreferences, validatePreferences, replacePreferences, type Preferences } from "./preferences";

type Usage = components["schemas"]["Usage"];
type Category = "analysis" | "partial" | "strength";
const kinds = ["records","analysis","partial","strength","study","models"] as const;
const file = ref<HTMLInputElement>();
const usage = shallowRef<Usage>();
const reading = ref(false);
const pending = ref<Category>();
const draft = shallowRef<Preferences>();
const error = ref("");
const alert = ref<HTMLElement>();
const status = ref<HTMLElement>();
const message = ref("");
const controller = new AbortController();
const signal = controller.signal;
onBeforeUnmount(() => controller.abort());

function format(bytes: number) {
  return bytes < 1024 ? bytes + " B" : bytes < 1048576 ? (bytes/1024).toFixed(1)+" KiB" : (bytes/1048576).toFixed(1)+" MiB";
}
function clearDraft() {
  pending.value = undefined;
  draft.value = undefined;
}
async function run(work: () => Promise<void>, fallback: "space.offline" | "space.unconfirmed" | "space.error" = "space.error") {
  if (reading.value || signal.aborted) return;
  reading.value = true;
  error.value = message.value = "";
  try { await work(); }
  catch (e) {
    if (fallback !== "space.error") usage.value = undefined;
    error.value = e instanceof ApiError ? errText(e) : t(fallback);
  }
  finally {
    reading.value = false;
    await nextTick();
    if (!signal.aborted) {
      const feedback = alert.value ?? status.value;
      feedback?.scrollIntoView({block:"center"});
      if (alert.value) alert.value.focus({preventScroll:true});
    }
  }
}
function refresh() {
  clearDraft();
  void run(async () => {
    usage.value = await api<Usage>("/api/storage/usage",{},signal);
  }, "space.offline");
}
onMounted(refresh);
function clear(category: Category) {
  const stamp = usage.value?.[category].stamp;
  clearDraft();
  if (!stamp) return;
  void run(async () => {
    usage.value = await command("/api/storage/clear",{category,stamp,confirm:true},signal);
    message.value=t("space.cleared");
  }, "space.unconfirmed");
}
function download() {
  clearDraft();
  void run(async () => {
    const data=exportPreferences(localStorage);
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
    a.download="IfGo-preferences.json";
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  });
}
function readFile() {
  const selected=file.value?.files?.[0];
  if (!selected) return;
  file.value!.value="";
  clearDraft();
  void run(async () => {
    if (selected.size>32*1024*1024) throw new Error();
    const data=validatePreferences(JSON.parse(await selected.text()));
    if (!signal.aborted) draft.value=data;
  });
}
function apply() {
  const data=draft.value;
  clearDraft();
  void run(async () => {
    if (!data) return;
    replacePreferences(localStorage,data);
    location.reload();
  });
}
</script>

<template>
  <section class="local-data">
    <div class="storage-actions">
      <h2>{{t("space.title")}}</h2>
      <UiButton id="dlg-close" @click="closeDialog">{{t("study.close")}}</UiButton>
    </div>
    <p v-if="error" role="alert" ref="alert" tabindex="-1">{{error}}</p>
    <p v-if="message || reading" role="status" ref="status">{{reading?t("study.working"):message}}</p>
    <template v-if="usage">
      <p><b>{{ t("space.path") }}</b><br>{{ usage.records_dir }}</p>
      <p><b>{{ t("space.engines") }}</b><br>{{ usage.models_dir }}</p>
      <article v-for="k in kinds" :key="k">
        <div class="storage-actions">
          <b>{{t(`space.${k}`)}}</b>
          <span>{{ t("space.summary",{n:usage[k].count ?? 0, size:format(usage[k].size ?? 0)}) }}</span>
          <UiButton v-if="(k==='analysis'||k==='partial'||k==='strength') && usage[k].removable"
            :id="'clear-'+k" :disabled="reading" @click="clearDraft(); pending=k">{{t("space.clear")}}</UiButton>
        </div>
        <template v-if="pending && pending===k">
          <p>{{t("space.ask",{kind:t(`space.${k}`),n:usage[k].removable ?? 0})}}</p>
          <div class="storage-actions">
            <UiButton id="cancel-clear" @click="clearDraft">{{t("study.cancel")}}</UiButton>
            <UiButton id="confirm-clear" variant="danger" :disabled="reading" @click="clear(pending)">{{t("space.confirm")}}</UiButton>
          </div>
        </template>
      </article>
      <p>{{ t("space.protected") }}</p>
    </template>
    <UiButton id="space-refresh" @click="refresh" :disabled="reading">{{t("space.refresh")}}</UiButton>
    <h3>{{t("space.preferences")}}</h3>
    <p>{{ t("space.notice") }}</p>
    <div class="storage-actions">
      <UiButton id="prefs-export" @click="download" :disabled="reading">{{t("space.export")}}</UiButton>
      <UiButton id="prefs-import" @click="file?.click()" :disabled="reading">{{t("space.import")}}</UiButton>
      <input id="prefs-file" ref="file" type="file" hidden accept=".json" @change="readFile" />
    </div>
    <template v-if="draft">
      <p>{{t("space.replace")}}</p>
      <div class="storage-actions">
        <UiButton @click="clearDraft">{{t("study.cancel")}}</UiButton>
        <UiButton id="prefs-confirm" variant="primary" :disabled="reading" @click="apply">{{t("space.apply")}}</UiButton>
      </div>
    </template>
  </section>
</template>

<style>
.local-data { overflow-wrap:anywhere; line-height:1.55; }
.storage-actions { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.storage-actions h2,.storage-actions b { margin:0 auto 0 0; }
.local-data h3 { margin:20px 0 8px; }
.local-data p { margin:12px 0; font-size:14px; color:var(--ink-dim); }
.local-data [role=alert] { color:var(--red); }
.local-data article { padding:10px 0; border-top:1px solid var(--panel-edge); }
.local-data .btn { padding:7px 11px; min-height:36px; white-space:normal; }
</style>
