<script setup lang="ts">
import { computed, ref, shallowRef, onMounted, onBeforeUnmount, nextTick } from "vue";
import { api, command, ApiError } from "../../api";
import { GoBoard } from "../../board";
import type { Marker } from "../../board-art";
import type { components } from "../../generated/api";
import { closeDialog } from "../../ui/dialog";
import UiButton from "../../ui/UiButton.vue";
import { coordName } from "../../domain/format";
import { rateText } from "../../domain/rates";
import { analysisSource } from "../../model-label";
import { t, errText } from "../../i18n";

type Wire = components["schemas"];
type Card = Wire["Card"];
const catalog = shallowRef<Wire["StudyCatalog"]>();
const question = shallowRef<Wire["Question"]>();
const result = shallowRef<Wire["Comparison"]>();
const current = computed(() => result.value?.card ?? question.value?.card);
const tab = ref<"due" | "all" | "archived">("due");
const canvas = ref<HTMLCanvasElement>();
const file = ref<HTMLInputElement>();
const heading = ref<HTMLElement>();
const busy = ref(false);
const error = ref("");
const note = ref("");
const removing = ref("");
const focus = ref(0);
const keyboard = ref(false);
const life = new AbortController();
const signal = life.signal;
let board: GoBoard | undefined;
let retryPayload: Wire["AttemptRequest"] | undefined;
const dueCount = computed(() => catalog.value?.cards.filter(c =>
  c.active && !c.archived && c.due <= catalog.value!.now).length ?? 0);
const rows = computed(() => catalog.value?.cards.filter(c =>
  tab.value === "archived" ? c.archived : !c.archived &&
  (tab.value === "all" || (c.active && c.due <= catalog.value!.now))) ?? []);
function stamp(n: number) { return new Date(n * 1000).toLocaleDateString(); }
function stone(c: number) { return t(c === 1 ? "stone.black" : "stone.white"); }
function point(p: number | null) {
  return p === null ? t("rv.pass_move") : coordName(p, current.value!.size);
}
function due(card: Card) {
  return card.due <= (catalog.value?.now ?? 0) ? t("study.today") : t("study.next", {date: stamp(card.due)});
}
function info(c: Card) {
  return [t("study.id", {id:c.exercise.slice(0,6)}), t("study.edition",{v:c.number}),
    t("board.lines",{n:c.size}), t("study.count",{n:c.attempts})].join(" · ");
}
async function run(work: () => Promise<void>) {
  if (busy.value || signal.aborted) return;
  busy.value = true;
  error.value = note.value = removing.value = "";
  try {
    await work();
  } catch (e) {
    if (!signal.aborted) error.value = e instanceof ApiError ? errText(e) : t("study.error");
  } finally {
    busy.value = false;
  }
}
function dispose() {
  board?.dispose();
  board = undefined;
}
onBeforeUnmount(() => { life.abort(); dispose(); });
function list() {
  return run(async () => {
    const loaded = await api<Wire["StudyCatalog"]>("/api/study/cards", undefined, signal);
    if (signal.aborted) return;
    catalog.value = loaded;
    dispose();
    question.value = result.value = undefined;
    retryPayload = undefined;
    heading.value?.focus();
  });
}
onMounted(() => {
  void list();
  window.addEventListener("keydown", e => {
    if (canvas.value && e.target === canvas.value) keys(e);
  }, {capture:true,signal});
});

function paint() {
  if (!board) return;
  const marks = new Map<number, Marker>();
  const r = result.value;
  board.clickableColor = r ? null : question.value!.diagram.color;
  if (r) {
    const { played, best } = r.answer;
    const last = r.history[0];
    if (last && last.point !== null) marks.set(last.point,{label:t("practice.mymark"),kind:"mine"});
    if (played !== null) marks.set(played,{label:t("practice.actual").slice(0,1),kind:"played"});
    if (best !== null) marks.set(best,{label:t("practice.topmark"),kind:"first"});
  } else if (keyboard.value) {
    marks.set(focus.value,{label:"＋",kind:"mine"});
  }
  board.setComparison(marks);
}
function open(c: Card, compare=false) {
  return run(async () => {
    const query = "?edition=" + encodeURIComponent(c.edition);
    const q = await api<Wire["Question"]>("/api/study/question"+query, undefined, signal);
    const r = compare ? await api<Wire["Comparison"]>("/api/study/history"+query, undefined, signal) : undefined;
    if (signal.aborted) return;
    dispose();
    question.value=q;
    result.value=r;
    retryPayload=undefined;
    keyboard.value=false;
    focus.value=Math.floor(q.card.size/2)*(q.card.size+1);
    await nextTick();
    if (!canvas.value || signal.aborted) return;
    board=new GoBoard(canvas.value, {onPlay:p=>void submit("play",p)});
    board.setSize(q.diagram.size);
    board.mode="review";
    board.setHistory(q.diagram.moves);
    board.setPosition(q.grid, q.diagram.moves[q.diagram.moves.length-1]?.point ?? null, q.diagram.color);
    paint();
    if (compare) heading.value?.focus();
    else canvas.value.focus();
  });
}
function keys(e: KeyboardEvent) {
  if (!question.value || result.value || busy.value) return;
  const size=question.value.card.size;
  const p=focus.value;
  switch (e.key) {
    case "ArrowLeft": if (p%size) focus.value--; break;
    case "ArrowRight": if (p%size<size-1) focus.value++; break;
    case "ArrowUp": if (p>=size) focus.value-=size; break;
    case "ArrowDown": if (p+size<size*size) focus.value+=size; break;
    case "Enter": case " ": void submit("play",p); break;
    default: return;
  }
  e.preventDefault();
  keyboard.value=true;
  paint();
}
function submit(action: Wire["AttemptRequest"]["action"], p: number | null) {
  const c = question.value?.card;
  if (!c || result.value) return;
  return run(async () => {
    if (!retryPayload || retryPayload.point !== p || retryPayload.action !== action) {
      retryPayload={edition:c.edition, revision:c.revision, action,point:p,
        request_id:crypto.randomUUID().replace(/-/g,"")};
    }
    result.value=await command("/api/study/attempts",retryPayload,signal);
    paint();
    heading.value?.focus();
  });
}
async function toggleDelete(c: Card, show: boolean) {
  removing.value=show ? c.edition : "";
  await nextTick();
  if (!signal.aborted) document.getElementById(show ? "cancel-study-delete" : "delete-"+c.edition)?.focus();
}
function manage(c: Card, action: Wire["Manage"]["action"]) {
  return run(async () => {
    catalog.value=await command("/api/study/manage",{edition:c.edition,action,confirm:action==="delete"},signal);
    if (action==="reanalyze") {
      note.value=t("study.updated");
      tab.value="all";
    }
    if (action==="restore") tab.value="all";
  });
}
function retry(request_id:string) {
  return run(async () => {
    result.value=await command("/api/study/retry",{request_id},signal);
    paint();
  });
}
function saveFile() {
  return run(async () => {
    const data = await api<Wire["StudyExport"]>("/api/study/export",undefined,signal);
    const link=document.createElement("a");
    link.download="IfGo-study.json";
    link.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:"application/json"}));
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  });
}
function readFile() {
  const input=file.value;
  const selected=input?.files?.[0];
  if (!selected) return;
  input!.value="";
  return run(async () => {
    const data=JSON.parse(await selected.text());
    catalog.value=await command("/api/study/import",data,signal);
    tab.value="all";
  });
}
</script>

<template>
  <section class="study">
    <div class="study-head">
      <h2 ref="heading" tabindex="-1">{{ t("study.title") }}</h2>
      <UiButton v-if="current" :disabled="busy" id="study-list" @click="list">{{t("study.back")}}</UiButton>
      <UiButton id="dlg-close" @click="closeDialog">{{ t("study.close") }}</UiButton>
    </div>
    <p v-if="error" class="study-error" role="alert">{{error}}</p>
    <p v-if="note || busy" role="status">{{busy ? t("study.working") : note}}</p>
    <template v-if="!current">
      <div class="study-actions">
        <UiButton variant="toggle" id="study-due" :pressed="tab==='due'" @click="tab='due'; removing=''">{{ t("study.due") }} · {{dueCount}}</UiButton>
        <UiButton variant="toggle" id="study-all" :pressed="tab==='all'" @click="tab='all'; removing=''">{{t("study.all")}}</UiButton>
        <UiButton variant="toggle" :pressed="tab==='archived'" @click="tab='archived'; removing=''">{{t("study.archived")}}</UiButton>
      </div>
      <p v-if="!rows.length && !busy" class="study-empty">{{t(!catalog?.cards.length ? "study.empty" : tab==="due" ? "study.none" : "menu.blank")}}</p>
      <article v-for="c in rows" :key="c.edition" class="study-row">
        <div>
          <b>{{stone(c.color)}} · {{t("study.number",{n:c.n})}}</b>
          <small>{{info(c)}}</small>
          <em>{{ c.active ? due(c) : t("study.old") }}</em>
        </div>
        <div v-if="removing===c.edition" class="study-actions">
          <strong>{{ t("study.warning") }}</strong>
          <UiButton id="cancel-study-delete" @click="toggleDelete(c,false)">{{ t("study.cancel") }}</UiButton>
          <UiButton variant="danger" :disabled="busy" @click="manage(c,'delete')">{{t("study.delete")}}</UiButton>
        </div>
        <div v-else class="study-actions">
          <UiButton v-if="c.active && !c.archived" class="study-start" variant="primary" :disabled="busy" @click="open(c)">{{t("study.start")}}</UiButton>
          <UiButton :disabled="busy" class="study-history" @click="open(c,true)">{{ t("study.history") }}</UiButton>
          <UiButton v-if="!c.archived && !c.active" :disabled="busy" @click="manage(c,'activate')">{{t("study.activate")}}</UiButton>
          <UiButton v-if="c.active && !c.archived" :disabled="busy" @click="manage(c,'reanalyze')">{{t("study.reanalyze")}}</UiButton>
          <UiButton v-if="c.active" :disabled="busy" @click="manage(c,c.archived?'restore':'archive')">{{t(c.archived?"study.restore":"study.archive")}}</UiButton>
          <UiButton v-if="c.archived && c.active" :disabled="busy" variant="danger" :id="'delete-'+c.edition" @click="toggleDelete(c,true)">{{ t("study.delete") }}</UiButton>
        </div>
      </article>
      <details class="study-transfer">
        <summary>{{ t("study.transfer") }}</summary>
        <p>{{t("study.privacy")}}</p>
        <div class="study-actions">
          <UiButton :disabled="busy || !catalog?.cards.length" @click="saveFile">{{t("study.export")}}</UiButton>
          <UiButton :disabled="busy || !!catalog?.cards.length" @click="file?.click()">{{t("study.import")}}</UiButton>
          <input type="file" hidden ref="file" accept=".json" @change="readFile" />
        </div>
      </details>
    </template>
    <div v-else-if="question" class="study-work">
      <div class="board-frame">
        <canvas ref="canvas" id="study-board" :tabindex="result ? -1 : 0" :aria-label="t('study.to_play',{side:stone(current.color)})"></canvas>
      </div>
      <div class="study-aside">
        <small>{{ info(current) }}</small>
        <h3>{{stone(current.color)}} · {{ t("study.number",{n:current.n}) }}</h3>
        <template v-if="!result">
          <p>{{ t("study.to_play",{side:stone(current.color)}) }}</p>
          <b v-if="keyboard" aria-live="polite">{{point(focus)}}</b>
          <div class="study-actions">
            <UiButton id="study-pass" :disabled="busy" @click="submit('pass',null)">{{t("rv.pass_move")}}</UiButton>
            <UiButton id="study-reveal" :disabled="busy" @click="submit('reveal',null)">{{t("study.reveal")}}</UiButton>
          </div>
        </template>
        <template v-else>
          <p>{{analysisSource(result.answer.model,result.answer.visits)}} · {{result.answer.backend}}</p>
          <p>{{ t("practice.actual") }} <b>{{point(result.answer.played)}}</b> · {{ rateText(result.answer.after.winrate_black,current.color) }}</p>
          <p>{{ t("practice.best") }} <b>{{point(result.answer.best)}}</b> · {{ rateText(result.answer.top.winrate_black,current.color) }}</p>
          <em>{{due(current)}}</em>
          <UiButton v-if="current.active && !current.archived" :disabled="busy" id="study-again" variant="primary" @click="open(current)">{{t("study.again")}}</UiButton>
          <h4>{{t("study.compare")}}</h4>
          <article v-for="a in result.history" :key="a.request_id" class="study-attempt">
            <small>{{ new Date(a.at*1000).toLocaleString() }}</small>
            <b v-if="a.action!=='reveal'">{{point(a.point)}} · </b>
            <template v-if="a.status==='scored' && a.grade">
              {{t(`hint.grade_${a.grade}`)}}
              <span v-if="a.loss!=null && a.grade!=='preferred'">{{t("practice.loss",{x:a.loss.toFixed(1)})}}</span>
              <small v-if="!a.advanced">{{ t("study.advanced_no") }}</small>
            </template>
            <template v-else>{{t(a.status==="pending"?"study.pending":a.status==="revealed"?"study.revealed":a.status==="interrupted"?"study.interrupted":"study.unscored")}}</template>
            <UiButton v-if="a.status==='unscored'||a.status==='interrupted'" :disabled="busy" @click="retry(a.request_id)">{{ t("study.retry") }}</UiButton>
          </article>
        </template>
        <small>{{t("study.note")}}</small>
      </div>
    </div>
  </section>
</template>

<style>
#dialog:has(.study) { width:min(980px,95vw); }
.study { overflow-wrap:anywhere; line-height:1.55; }
.study-head,.study-actions,.study-row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.study-head { margin-bottom:18px; }
.study-head h2 { margin:0 auto 0 0; }
.study-row,.study-attempt,.study-transfer { border-top:1px solid var(--panel-edge); padding-block:13px; }
.study-row { justify-content:space-between; }
.study-row .study-actions { margin:0; }
.study-actions,.study-empty,.study p,.study h4 { margin-block:12px; }
.study-empty { background:var(--soft); padding:24px; border-radius:10px; }
.study em,.study small { display:block; color:var(--ink-dim); font-size:13px; }
.study em { color:var(--jade); font-style:normal; font-weight:600; margin-bottom:8px; }
.study .btn { min-height:36px; padding:7px 11px; white-space:normal; }
.study-work { display:grid; gap:24px; grid-template-columns:minmax(0,1.5fr) minmax(0,1fr); }
.study-work .board-frame { min-width:0; width:100%; max-width:64dvh; margin-inline:auto; }
.study-aside { min-width:0; }
.study-aside h3 { font:600 22px var(--serif); margin-top:8px; }
.study-error { color:var(--red); }
.study-transfer summary { cursor:pointer; }
@media (max-width:700px) {
  .study-work { grid-template-columns:minmax(0,1fr); gap:16px; }
  .study-head h2 { flex-basis:100%; }
}
</style>
