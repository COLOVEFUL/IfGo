<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef, computed } from "vue";
import { t, errText } from "../../i18n";
import { api, onWs } from "../../api";
import { isScreen, showScreen } from "../../app/ports";
import { closeDialog } from "../../ui/dialog";
import UiButton from "../../ui/UiButton.vue";
import { analysisSource } from "../../model-label";
import type { RecordDetail, ReviewControlReply } from "../../types";
import { compareRecent, type Selection } from "../review/recent";
import type {DeskModel} from "../../screens/menu";
import SaveGrowth from "../growth/SaveGrowth.vue";
import { choices } from "./recentChoices";

defineProps<{desk:DeskModel;resume:()=>void}>();
const details = shallowRef(new Map<string, RecordDetail>());
const busy = ref(false);
const error = ref("");
const editing = ref(true);
const life = new AbortController();
const modes = ["human", "ai"] as const;
const updating = ref(new Set<string>());
const selected = computed(() => [...choices.values()].map(c => ({
  ...c, record: details.value.get(c.file), updating:updating.value.has(c.file)
})));
const groups = computed(() => compareRecent(selected.value));
const load = (file: string) => api<RecordDetail>("/api/records/" + encodeURIComponent(file), undefined, life.signal);
async function occupied(file: string, version: string) {
  const result = await api<ReviewControlReply>("/api/review/snapshot?" +
    new URLSearchParams({ file, record_version:version }), undefined, life.signal);
  if (result.kind !== "job") return false;
  const job = result.job;
  return job.file !== file || job.record_version !== version || (job.status !== "done" && job.status !== "error");
}
// 比较过程中任务状态一旦改变，用户需重新核对后再纳入该盘。
const unsubscribe = onWs(ev => {
  if (ev.type === "review_status" || ev.type === "review_progress" ||
      ev.type === "review_done" || ev.type === "review_error") {
    if (choices.has(ev.job.file)) updating.value.add(ev.job.file);
  }
});
onBeforeUnmount(unsubscribe);
async function read(compare: boolean) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  const data = new Map<string, RecordDetail>();
  updating.value = new Set<string>();
  try {
    for (const c of choices.values()) {
      if (life.signal.aborted) return;
      try {
        const r = await load(c.file);
        if (life.signal.aborted) return;
        if (c.version !== r.record_version || r.file !== c.file) continue;
        if (!c.modeChecked && r.local_context) {
          c.mode=r.local_context.includes("T")?"teaching":r.local_context==="A"?"assisted":"ordinary";
          c.modeChecked=true;
        }
        if (r.player_color) {
          c.side = r.player_color;
          c.opponent = "ai";
          c.rank = r.player_color === 1 ? r.white : r.black;
        }
        if (compare && await occupied(c.file, c.version)) updating.value.add(c.file);
        data.set(c.file, r);
      } catch {
        // 逐盘列为不可用，其他有效棋谱仍可比较。
      }
    }
    details.value = data;
    editing.value = !compare;
  } finally { busy.value = false; }
}
async function visit(r: RecordDetail, n: number, side?: number) {
  if (busy.value || !isScreen("menu")) return;
  busy.value = true;
  error.value = "";
  try {
    const latest = await load(r.file);
    if (life.signal.aborted || !isScreen("menu")) return;
    if (await occupied(r.file, r.record_version) || updating.value.has(r.file) || latest.file !== r.file || latest.record_version !== r.record_version || latest.analysis_revision !== r.analysis_revision) {
      error.value = t("recent.changed");
      return;
    }
    const ref = { file:r.file, version:r.record_version, analysis:r.analysis_revision };
    closeDialog();
    window.dispatchEvent(new CustomEvent("open-review", { detail: side ? { ...ref, first:true, side, target:n } : { ...ref, recent:true, moves:n } }));
    showScreen("review");
  } catch(e) {
    if (!life.signal.aborted) error.value = errText(e);
  } finally { busy.value = false; }
}
function label(c: Selection) {
  return c.record ? c.record.date + " · " + c.record.black + " / " + c.record.white : t("recent.unavailable");
}
onMounted(() => void read(false));
onBeforeUnmount(() => life.abort());
</script>

<template>
  <section class="recent-report">
    <header>
      <h2>{{ t("recent.title") }}</h2>
      <UiButton id="dlg-close" @click="closeDialog">{{ t("study.close") }}</UiButton>
    </header>
    <p>{{ t("recent.help") }}</p>
    <p role="status" v-if="busy">{{ t("rec.loading") }}</p>
    <p role="alert" class="recent-error" v-if="error">{{ error }}</p>
    <template v-if="editing">
      <div class="recent-pick" v-for="c in selected" :key="c.file">
        <strong>{{ label(c) }}</strong>
        <small>{{ c.file }}</small>
        <div v-if="c.record" class="recent-actions">
          <label>{{ t("recent.side") }}
            <select :aria-label="t('recent.side')" :disabled="!!c.record.player_color || busy"
              :value="c.side ?? ''" @change="choices.get(c.file)!.side = Number(($event.target as HTMLSelectElement).value) === 1 ? 1 : 2">
              <option disabled value="">—</option>
              <option value="1">{{ t("stone.black") }}</option>
              <option value="2">{{ t("stone.white") }}</option>
            </select>
          </label>
          <label>{{ t("recent.kind") }}
            <select v-model="choices.get(c.file)!.opponent" :disabled="!!c.record.player_color || busy">
              <option value="">—</option>
              <option v-for="type in modes" :key="type" :value="type">{{ t(`recent.${type}`) }}</option>
            </select>
          </label>
          <label>{{ t("recent.mode") }}<small v-if="c.record.local_context">{{t("recent.detected",{mode:t(c.record.local_context==="TA"?"recent.both":c.record.local_context==="T"?"recent.teaching":c.record.local_context==="A"?"recent.assisted":"recent.ordinary")})}}</small>
            <select v-model="choices.get(c.file)!.mode" @change="choices.get(c.file)!.modeChecked=true" :disabled="busy">
              <option value="ordinary">{{ t("recent.ordinary") }}</option>
              <option value="teaching">{{ t("recent.teaching") }}</option>
              <option value="assisted">{{ t("recent.assisted") }}</option>
            </select>
          </label>
          <label v-if="c.opponent === 'ai'">{{ t("recent.rank") }}
            <input v-model.trim="choices.get(c.file)!.rank" :readonly="!!c.record.player_color" maxlength="60" />
          </label>
        </div>
        <UiButton :disabled="busy" @click="choices.delete(c.file)">{{ t("recent.remove") }}</UiButton>
      </div>
    </template>
    <template v-else>
      <p>{{ t("recent.method") }}</p>
      <SaveGrowth :desk="desk" :resume="resume" :selected="selected" />
      <article class="recent-set" v-for="({ rows, summary, older, newer }, index) of groups.sets" :key="index">
        <h3>{{ t("recent.group", { n: rows.length }) }} · {{ t(`recent.${rows[0].opponent || 'human'}`) }}
          {{ rows[0].opponent === 'ai' ? rows[0].rank : "" }} · {{ t(`recent.${rows[0].mode}`) }}</h3>
        <small>{{ t("board.lines", { n:rows[0].record.size }) }} · {{ rows[0].record.conditions?.origin || t("level.unknown") }} · {{ rows[0].record.conditions?.rule }} ·
          {{ t("recent.conditions", { h:rows[0].record.conditions!.handicap, k:rows[0].record.komi,
            main: rows[0].record.conditions!.main || "—", overtime: rows[0].record.conditions!.overtime || "—" }) }}
          · {{ analysisSource(rows[0].record.analysis!.model, rows[0].record.analysis!.visits) }}
          · {{ rows[0].record.analysis!.backend }} · {{ rows[0].record.analysis!.fingerprint?.slice(0,8) }}</small>
        <p v-if="summary" class="recent-median">{{ t("recent.median", {
          m:summary.median.toFixed(2), low:summary.low.toFixed(2), high:summary.high.toFixed(2) }) }}</p>
        <p v-if="older && newer">{{ t("recent.change", { a:older.median.toFixed(2), b:newer.median.toFixed(2) }) }}</p>
        <div class="recent-pick" v-for="row in rows" :key="row.record.file">
          <strong>{{ row.record.date }} · {{ t(row.side === 1 ? "stone.black" : "stone.white") }} ·
            {{ t("recent.loss", { n:row.rated, x:row.loss.toFixed(2) }) }}</strong>
          <small>{{ row.record.file }}</small>
          <span v-if="row.windows">{{ t("recent.windows", { a:row.windows[0].toFixed(2), b:row.windows[1].toFixed(2) }) }}</span>
          <div class="recent-actions">
            <UiButton :disabled="busy" @click="visit(row.record, row.target ?? 0)">{{ t("strength.jump") }} {{ row.target }}</UiButton>
            <UiButton v-if="row.target" :disabled="busy" variant="primary" @click="visit(row.record, row.target, row.side)">
              {{ t("practice.retry_move") }} {{ row.target }}
            </UiButton>
          </div>
        </div>
      </article>
      <div v-for="x of groups.excluded" :key="x.file" class="recent-pick">
        <small>{{ x.file }}</small>{{ t(`recent.${x.reason}`) }}
      </div>
    </template>
    <div class="recent-actions" v-if="choices.size">
      <UiButton :disabled="busy" v-if="!editing" @click="editing = true">{{ t("recent.edit") }}</UiButton>
      <UiButton :disabled="busy" v-else @click="choices.clear()">{{ t("recent.clear") }}</UiButton>
      <UiButton variant="primary" id="recent-run" :disabled="busy" @click="read(true)">{{ t("recent.compare") }}</UiButton>
    </div>
  </section>
</template>

<style>
#dialog:has(.recent-report) { width:min(95vw, 780px) }
.compare-choice,.recent-actions,.recent-report header { display:flex; gap:10px; flex-wrap:wrap; align-items:center }
.compare-choice input { width:18px; height:18px; accent-color:var(--jade) }
.recent-report { line-height:1.6; font-variant-numeric:tabular-nums; overflow-wrap:anywhere }
.recent-report header { justify-content:space-between }
.recent-report p { margin:12px 0 }
.recent-report small { display:block; color:var(--ink-dim); font-size:13px }
.recent-pick { border-top:1px solid var(--panel-edge); padding:12px 0 }
.recent-actions { margin-top:9px }
.recent-actions label { display:grid; gap:3px; max-width:100%; font-size:14px }
.recent-actions :is(input,select) { min-width:0; padding:6px; min-height:40px; border-radius:6px; max-width:100%; font:inherit }
.recent-pick>.btn { margin-top:8px }
.recent-set { border-top:2px solid var(--jade); padding:14px 0 }
.recent-median { font-size:18px; color:var(--jade); font-weight:600 }
.recent-error { color:var(--red) }
</style>
