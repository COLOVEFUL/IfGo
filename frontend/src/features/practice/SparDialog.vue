<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { t } from "../../i18n";
import { command, onWs } from "../../api";
import { GoBoard } from "../../board";
import { replay } from "../../domain/replay";
import { pointLabel } from "./feedback";
import { practiceLine, lineError } from "../../practice-lines";
import { analysisSource } from "../../model-label";
import UiButton from "../../ui/UiButton.vue";
import type { BodyOf, RecordDetail, VariationMove } from "../../types";
import type { KeyMove } from "../../key-moves";

const props = defineProps<{
  record: RecordDetail; item: KeyMove; request: BodyOf<"/api/review/practice">; first: VariationMove;
}>();
const emit = defineEmits<{ close: [] }>();
const root = ref<HTMLDialogElement>();
const canvas = ref<HTMLCanvasElement>();
const played = shallowRef<VariationMove[]>([props.first]);
const reference = shallowRef<RecordDetail["moves"]>([]);
const step = ref(1);
const comparing = ref(false);
const ended = ref(false);
const busy = ref(false);
const error = ref("");
const { record, item, request } = props;
const prefix = record.moves.slice(0, item.n - 1);
const visible = computed(() => comparing.value ? reference.value : played.value);
const last = computed(() => visible.value[step.value - 1]);
const source = analysisSource(request.model,request.visits);
let board: GoBoard | undefined;
let work: AbortController | undefined;
let engine: string | undefined;
let pending = [props.first.point];
const interrupted = ref(false);
// 步进按钮在首尾或换线时会禁用，避免键盘焦点掉到底层页面。
watch([busy, ended, comparing, step, interrupted], () => {
  const dialog = root.value;
  if (!dialog?.open || busy.value) return;
  const active = document.activeElement;
  if (active && dialog.contains(active) && !active.matches(":disabled")) return;
  dialog.querySelector<HTMLButtonElement>("#spar-restart, #spar-reference:enabled, #spar-pass:enabled, #spar-stop, #spar-close")?.focus({ preventScroll:true });
}, {flush:"post"});
function invalidate() {
  work?.abort();
  busy.value = false;
  interrupted.value = true;
  comparing.value = false;
  reference.value = [];
  ended.value = true;
  step.value = Math.min(step.value, played.value.length);
  error.value = t("spar.changed");
  draw();
}
const off = onWs(event => { if (event.type === "engine_restarted") invalidate(); });
function restart() {
  engine = undefined;
  pending = [props.first.point];
  step.value = 1;
  played.value = [props.first];
  reference.value = [];
  comparing.value = ended.value = interrupted.value = false;
  void reply();
}

function draw() {
  if (!board) return;
  const moves = [...prefix, ...visible.value.slice(0,step.value)];
  const grid = new Int8Array(record.size ** 2);
  replay(grid, { ...record, moves }, moves.length);
  board.setHistory(moves);
  board.setPosition(grid, last.value?.point ?? null, 3 - last.value.color);
  board.clickableColor = !ended.value && !busy.value && engine ? item.color : null;
}
function moveTo(n: number) {
  if (!ended.value) return;
  step.value = Math.max(1,Math.min(n,Math.min(played.value.length,visible.value.length)));
  draw();
}
function stop() {
  work?.abort();
  ended.value = true;
  busy.value = false;
  step.value = played.value.length;
  draw();
}
function leave() {
  work?.abort();
  root.value?.close();
  emit("close");
}
function play(point: number | null) {
  if (ended.value || busy.value || !engine) return;
  pending = [...played.value.map(m => m.point),point];
  void reply();
}
async function reply() {
  if (busy.value || ended.value) return;
  const own = work = new AbortController();
  busy.value = true;
  error.value = "";
  draw();
  try {
    const response = await command("/api/review/spar", {...request, sequence:pending, engine_id:engine}, own.signal);
    if (own.signal.aborted) return;
    const result = response.moves;
    if (response.n !== item.n || response.record_version !== record.record_version ||
        !response.engine_id || (engine && engine !== response.engine_id) || response.visits !== request.visits ||
        (result.length !== pending.length + 1 && !(response.ended && result.length === pending.length)) ||
        result.some((m,i) => m.color !== (i%2 ? 3-item.color : item.color) ||
          (i < pending.length && pending[i] !== m.point) || (m.point != null && m.point >= record.size**2)))
      throw new Error(t("pv.failed"));
    played.value = result;
    engine = response.engine_id;
    step.value = result.length;
    ended.value = response.ended;
  } catch(e) {
    if (!own.signal.aborted) error.value = lineError(e);
  } finally {
    if (!own.signal.aborted) { busy.value = false; draw(); }
  }
}
async function compare() {
  if (busy.value || !ended.value || interrupted.value) return;
  if (comparing.value) { comparing.value = false; draw(); return; }
  if (played.value.length === 1) {
    // 首应返回前结束时，只有两种首手可比较。沿用已冻结的一选，无需再请求。
    reference.value = [{ color:props.first.color, point:item.before.best!.point ?? null }];
    comparing.value = true;
    step.value = 1;
    error.value = "";
    draw();
    return;
  }
  const own = work = new AbortController();
  error.value = "";
  busy.value = true;
  try {
    for await (const chunk of practiceLine({ ...request, engine_id:engine }, item, "top", own.signal)) {
      if (own.signal.aborted) return;
      if (chunk.done || chunk.moves.length >= played.value.length) {
        reference.value = chunk.moves;
        comparing.value = true;
        moveTo(step.value);
        break;
      }
    }
  } catch(e) {
    if (!own.signal.aborted) error.value = lineError(e);
  } finally {
    if (!own.signal.aborted) { busy.value = false; own.abort(); }
  }
}
onMounted(() => {
  window.addEventListener("ifgo-instance",invalidate);
  root.value!.showModal();
  board = new GoBoard(canvas.value!, { onPlay:play });
  board.setSize(record.size);
  board.mode = "review";
  void reply();
});
onBeforeUnmount(() => {
  off();
  window.removeEventListener("ifgo-instance",invalidate);
  work?.abort(); board?.dispose(); root.value?.close();
});
</script>

<template>
  <dialog ref="root" class="spar" aria-labelledby="spar-title" @cancel.prevent="leave"
    @keydown.stop @keydown.esc.prevent.stop="leave" @keydown.left.prevent="moveTo(step-1)" @keydown.right.prevent="moveTo(step+1)">
    <div class="spar-wrap">
      <div class="board-frame"><canvas id="spar-board" ref="canvas" :aria-label="t('spar.title')"></canvas></div>
      <section>
        <h2 id="spar-title">{{ t("spar.title") }}</h2>
        <p>{{ t("spar.side", { color:t(item.color === 1 ? "stone.black" : "stone.white") }) }}</p>
        <small>{{ t("spar.engine") }} · {{ source }} · {{ request.backend }}</small>
        <small v-if="ended && played.length > 1">{{ t("spar.budget", { n:request.backend === "eigen" ? 80 : 200 }) }}</small>
        <p role="status" id="spar-status">{{ busy ? t("practice.estimate") : ended ? t("spar.finished") :
          engine ? t("spar.turn", { n: Math.floor(played.length/2) }) : t("pv.failed") }}</p>
        <p v-if="error" role="alert">{{ error }}</p>
        <strong>{{ t(comparing ? "practice.best_line" : "spar.mine") }} · {{ step }} ·
          {{ t(last.color === 1 ? "stone.black" : "stone.white") }} {{ pointLabel(last.point, record.size) }}</strong>
        <div v-if="!ended" class="practice-actions">
          <UiButton v-if="error" :disabled="busy" @click="reply">{{ t("queue.retry") }}</UiButton>
          <UiButton v-if="engine" :disabled="busy" id="spar-pass" @click="play(null)">{{ t("play.pass") }}</UiButton>
          <UiButton id="spar-stop" @click="stop">{{ t("spar.stop") }}</UiButton>
        </div>
        <div v-else class="practice-actions">
          <UiButton id="spar-prev" :disabled="step === 1" @click="moveTo(step-1)">{{ t("rv.prev") }}</UiButton>
          <UiButton id="spar-next" :disabled="step >= Math.min(visible.length, played.length)" @click="moveTo(step+1)">{{ t("rv.next") }}</UiButton>
          <UiButton v-if="interrupted" id="spar-restart" @click="restart">{{ t("spar.restart") }}</UiButton>
          <UiButton v-else id="spar-reference" :disabled="busy" @click="compare">{{ t(comparing ? "spar.mine" : "spar.reference") }}</UiButton>
        </div>
        <UiButton id="spar-close" @click="leave">{{ t("spar.back") }}</UiButton>
      </section>
    </div>
  </dialog>
</template>

<style>
.spar { width:min(96vw,1040px); max-height:94dvh; padding:clamp(12px,2vw,26px); background:var(--bg); border:0; border-radius:16px; color:var(--ink); margin:auto; overflow:auto }
.spar::backdrop { background:#102d3dd9 }
.spar-wrap { display:grid; grid-template-columns:minmax(0,1.6fr) minmax(230px,1fr); align-items:center; gap:20px }
.spar .board-frame { min-width:0; min-height:0; width:min(100%,79dvh); max-width:100%; height:auto; aspect-ratio:1; margin:auto }
.spar section { line-height:1.6; min-width:0; overflow-wrap:anywhere }
.spar h2 { font:700 24px var(--serif) }
.spar p { margin:10px 0 }
.spar small { display:block; color:var(--ink-dim); font-size:13px }
#spar-open { width:100%; margin-bottom:10px; color:var(--jade); border-color:var(--jade) }
.spar [role=alert] { color:var(--red) }
.spar .practice-actions .btn { min-width:85px }
#spar-reference { flex-basis:100% }
@media(max-width:710px) { .spar-wrap {grid-template-columns:minmax(0,1fr); gap:10px} .spar .board-frame { width:min(100%,60dvh) } .spar h2 {font-size:20px} }
</style>
