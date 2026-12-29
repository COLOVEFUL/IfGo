<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from "vue";
import UiButton from "../../ui/UiButton.vue";
import { closeDialog } from "../../ui/dialog";
import { api, command } from "../../api";
import { t, errText } from "../../i18n";
import type { RecordDetail, ReviewAnalysis } from "../../types";
import type { components } from "../../generated/api";
import { GoBoard } from "../../board";
import { replay } from "../../domain/replay";
import { pointLabel } from "../practice/feedback";
import { keyMoves } from "../../key-moves";

type Book = components["schemas"]["Notebook"];
type Branch = Book["branches"][number];
const props = defineProps<{ record: RecordDetail; navigate:(n:number)=>void; analysis:()=>ReviewAnalysis|null }>();
const book = shallowRef<Book>();
const active = shallowRef<Branch>();
const step = ref(0);
const text = ref("");
const confirming = ref(false);
const busy = ref(false);
const error = ref("");
const canvas = ref<HTMLCanvasElement>();
const current = ref("");
const cancel = ref<InstanceType<typeof UiButton>>();
const life = new AbortController();
const r = props.record;
const source = { file:r.file, record_version:r.record_version };
const keys = computed(() => new Set(keyMoves(r,props.analysis(),0,true).map(q => q.n)));
let board: GoBoard | undefined;
onBeforeUnmount(() => { life.abort(); board?.dispose(); });
function name(n: number) {
  const move = r.moves[n-1];
  return t("practice.question", { n, color:t(move.color === 1 ? "stone.black" : "stone.white") }) +
    " · " + pointLabel(move.point,r.size);
}
async function run(fn:()=>Promise<void>) {
  if (busy.value || life.signal.aborted) return;
  busy.value = true;
  error.value = "";
  try { await fn(); }
  catch(e) { if (!life.signal.aborted) error.value = errText(e); }
  finally { busy.value = false; }
}
function read() {
  return api<Book>("/api/notebook/record?" + new URLSearchParams(source), undefined, life.signal);
}
function go(n:number) {
  void run(async () => {
    const latest = await read();
    if (life.signal.aborted) return;
    if (latest.version !== book.value?.version) { error.value = t("notes.stale"); return; }
    closeDialog();
    props.navigate(n);
  });
}
function draw(n:number) {
  const branch = active.value;
  if (!board || !branch) return;
  step.value = Math.max(0,Math.min(n,branch.moves.length));
  const moves = [...r.moves.slice(0,branch.n), ...branch.moves.slice(0,step.value)];
  const grid = new Int8Array(r.size ** 2);
  replay(grid, {...r, moves}, moves.length);
  board.setHistory(moves);
  const last=moves[moves.length-1];
  board.setPosition(grid,last?.point ?? null,last ? 3-last.color : r.initial_player);
  current.value = step.value ? pointLabel(last.point,r.size) : t("practice.first");
}
async function select(branch?: Branch) {
  board?.dispose();
  board = undefined;
  active.value = branch;
  confirming.value = false;
  text.value = branch?.text ?? "";
  await nextTick();
  if (!branch || !canvas.value || life.signal.aborted || active.value !== branch) return;
  board = new GoBoard(canvas.value);
  board.mode = "review";
  board.setSize(r.size);
  board.clickableColor = null;
  draw(1);
  canvas.value.focus();
}
async function ask() {
  confirming.value = true;
  await nextTick();
  cancel.value?.focus();
}
function write(remove = false) {
  const branch = active.value;
  const version = book.value?.version;
  if (!branch || !version || (remove && !confirming.value)) return;
  void run(async () => {
    const updated = await command("/api/notebook/edit", { ...source, id:branch.id, version,
      action:remove ? "delete":"edit", confirm:remove, text:text.value.trim() },life.signal);
    if (life.signal.aborted) return;
    book.value = updated;
    await select();
  });
}
onMounted(() => run(async () => { book.value = await read(); }));
</script>

<template>
  <div class="notes-reader">
    <div class="notes-row"><h2>{{ t("notes.title") }}</h2>
      <UiButton id="dlg-close" @click="closeDialog">{{ t("study.close") }}</UiButton>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="busy" role="status">{{ t("rec.loading") }}</p>
    <template v-if="book && !active">
      <h3>{{ t("notes.marks") }}</h3>
      <div class="notes-row">
        <UiButton v-for="n in book.marks" :key="n" :data-mark="n" :disabled="busy" @click="go(n)">
          {{ name(n) }} {{ keys.has(n) ? ' · ' + t("practice.title") : '' }}
        </UiButton>
        <small v-if="!book.marks.length">{{ t("notes.noMarks") }}</small>
      </div>
      <h3>{{ t("notes.lines") }}</h3>
      <UiButton class="note-view" v-for="b in book.branches" :key="b.id" :disabled="busy" @click="select(b)">
        {{ t("notes.from", { n:b.n, count:b.moves.length }) }} · {{ b.text }}
      </UiButton>
      <small v-if="!book.branches.length">{{ t("notes.noLines") }}</small>
    </template>
    <template v-if="active">
      <div class="notes-row">
        <UiButton :disabled="busy" @click="select()">{{ t("study.back") }}</UiButton>
        <UiButton :disabled="busy" @click="go(active.n)">{{ t("practice.back", {n:active.n}) }}</UiButton>
      </div>
      <canvas id="note-board" data-dialog-keys @keydown.stop tabindex="0" ref="canvas" :aria-label="t('notes.lines')"
        @keydown.left.prevent="draw(step-1)" @keydown.right.prevent="draw(step+1)"></canvas>
      <div class="notes-row">
        <UiButton :aria-label="t('rv.prev')" id="note-prev" :disabled="step === 0" @click="draw(step-1)">‹</UiButton>
        <span>{{ step }} / {{ active.moves.length }} · {{ current }}</span>
        <UiButton :aria-label="t('rv.next')" id="note-next" :disabled="step === active.moves.length" @click="draw(step+1)">›</UiButton>
      </div>
      <textarea class="branch-note" rows="2" v-model="text" maxlength="240" :aria-label="t('notes.text')" />
      <div v-if="confirming" class="notes-row">
        <strong>{{ t("notes.confirm") }}</strong>
        <UiButton ref="cancel" :disabled="busy" @click="confirming=false">{{ t("study.cancel") }}</UiButton>
        <UiButton variant="danger" id="note-delete-confirm" :disabled="busy" @click="write(true)">{{ t("notes.delete") }}</UiButton>
      </div>
      <div v-else class="notes-row">
        <UiButton variant="danger" id="note-delete" :disabled="busy" @click="ask">{{ t("notes.delete") }}</UiButton>
        <UiButton variant="primary" id="note-edit" :disabled="busy || !text.trim()" @click="write()">{{ t("notes.save") }}</UiButton>
      </div>
    </template>
  </div>
</template>

<style>
.notes-reader { line-height:1.6; overflow-wrap:anywhere }
.notes-row { display:flex; gap:10px; justify-content:space-between; align-items:center; flex-wrap:wrap; margin-block:8px }
.notes-reader h3 { margin-top:18px }
.notes-reader .note-view { text-align:left; justify-content:start; width:100%; white-space:normal; margin-block:6px; height:auto }
.branch-note { resize:vertical; display:block; width:100%; margin:10px 0; font:inherit; padding:10px; border-radius:8px }
#note-board { width:min(100%,48vh); height:auto; aspect-ratio:1; margin:auto; display:block }
.move-bookmark { border:0; background:transparent; fill:none; padding:3px; vertical-align:middle; cursor:pointer; color:var(--ink-dim) }
.move-bookmark[aria-pressed=true] { fill:var(--jade); color:var(--jade) }
</style>
