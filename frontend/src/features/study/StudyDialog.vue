<script setup lang="ts">
import { computed, ref, shallowRef, onMounted, onBeforeUnmount, nextTick, watch } from "vue";
import { api, command, ApiError } from "../../api";
import { GoBoard } from "../../board";
import type { Marker } from "../../board-art";
import type { components } from "../../generated/api";
import { closeDialog, toast } from "../../ui/dialog";
import UiButton from "../../ui/UiButton.vue";
import ComparisonTable from "../practice/ComparisonTable.vue";
import Impact from "../practice/Impact.vue";
import { feedbackMarks, pointLabel, studyFeedback } from "../practice/feedback";
import { analysisSource } from "../../model-label";
import { t, errText } from "../../i18n";
import type { DeskActions, DeskModel } from "../../screens/menu";
import WeeklyView from "./WeeklyView.vue";
const weekly = ref(false);
import StudyClock from "./StudyClock.vue";
import AttemptHistory from "./AttemptHistory.vue";
import { scheduleText, studyTime, type Card } from "./schedule";
import { dueBatch, sameTicket, totals, type Outcome } from "./batch";
import { useStudyCatalog } from "./useStudyCatalog";

const props = defineProps<{ model: DeskModel; actions: DeskActions; batch?: boolean }>();
type Wire = components["schemas"];
const question = shallowRef<Wire["Question"]>();
const result = shallowRef<Wire["Comparison"]>();
const selected = shallowRef<Wire["Attempt"]>();
const feedback = computed(() => result.value && studyFeedback(result.value, selected.value));
const scoreStatus = computed(() => {
  const a = selected.value;
  if (!a || a.action === "reveal" || a.status === "scored") return "";
  const state = t(
    a.status === "pending"
      ? "study.pending"
      : a.status === "interrupted"
        ? "study.interrupted"
        : "study.no_score",
  );
  return available.value ? t("study.recorded", { state }) : state;
});
const scrolling = ref<HTMLElement>();
const current = computed(() => result.value?.card ?? question.value?.card);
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
const { catalog, readFailed, tab, rows, active, due, next, now, complete, refresh, changed, attempted } =
  useStudyCatalog(signal);
const schedule = computed(() => {
  const c = current.value;
  if (!c || readFailed.value) return;
  const live = catalog.value?.cards.find(
    (item) => item.exercise === c.exercise && item.edition === c.edition,
  );
  // 较新的评分回包可以补齐仍在目录中的版本。已经移除的版本只留本页只读棋形。
  if (!live) return;
  return live.revision >= c.revision ? live : c;
});
const available = computed(() => !!schedule.value?.active && !schedule.value.archived);
const sameRevision = computed(() => available.value && schedule.value?.revision === current.value?.revision);
const conflicted = ref(false);
const canAnswer = computed(() => sameRevision.value && !result.value && !conflicted.value);
const readonlyNote = computed(() => {
  if (!current.value || readFailed.value || !catalog.value) return "";
  const card = schedule.value;
  if (!card) return t("study.removed_readonly");
  if (!available.value) return scheduleText(card, now.value);
  if (!sameRevision.value) return t("study.reopen");
  return "";
});
watch(canAnswer, () => {
  keyboard.value = false;
  paint();
});
function goReview() {
  closeDialog();
  if (props.model.review) props.actions.review();
  else void props.actions.page(0);
}
function stone(c: number) {
  return t(c === 1 ? "stone.black" : "stone.white");
}
function point(p: number | null) {
  return pointLabel(p, current.value!.size);
}
function info(c: Card) {
  return [
    t("study.id", { id: c.exercise.slice(0, 6) }),
    t("study.edition", { v: c.number }),
    t("board.lines", { n: c.size }),
    t("study.count", { n: c.attempts }),
  ].join(" · ");
}
async function run(work: () => Promise<void>) {
  if (busy.value || signal.aborted) return;
  busy.value = true;
  error.value = note.value = removing.value = "";
  try {
    await work();
  } catch (e) {
    if (!signal.aborted) {
      if (grouped.value && current.value && e instanceof ApiError && e.code === "study.conflict") {
        conflicted.value = true;
        await refresh();
        error.value = t("batch.conflict");
      } else error.value = e instanceof ApiError ? errText(e) : t("study.error");
      scrolling.value?.scrollTo(0, 0);
    }
  } finally {
    busy.value = false;
  }
}
function dispose() {
  board?.dispose();
  board = undefined;
}
onBeforeUnmount(() => {
  life.abort();
  window.dispatchEvent(new Event("ifgo-study-return"));
  dispose();
});
function list() {
  return run(async () => {
    grouped.value = false;
    retryGroup.value = undefined;
    requests.clear();
    dispose();
    question.value = result.value = selected.value = undefined;
    retryPayload = undefined;
    scrolling.value?.scrollTo(0, 0);
    heading.value?.focus();
    await refresh();
  });
}
onMounted(() => {
  if (props.batch) void beginBatch();
  else void list();
  window.addEventListener(
    "keydown",
    (e) => {
      if (canvas.value && e.target === canvas.value) keys(e);
    },
    { capture: true, signal },
  );
});

function paint() {
  if (!board) return;
  const marks = feedback.value ? feedbackMarks(feedback.value) : new Map<number, Marker>();
  board.clickableColor = canAnswer.value ? question.value!.diagram.color : null;
  if (canAnswer.value && keyboard.value) {
    marks.set(focus.value, { label: "＋", kind: "mine" });
  }
  board.setComparison(marks);
}
const grouped = ref(!!props.batch);
const retryGroup = ref<"start" | "next" | "summary">();
const requests = new Map<number, Set<string>>();
const finished = ref(false);
const group = shallowRef<Card[]>([]);
const index = ref(0);
const outcomes = ref<Outcome[]>([]);
const summary = computed(() => totals(outcomes.value));

function beginBatch() {
  return run(async () => {
    retryGroup.value = "start";
    await refresh();
    if (signal.aborted || readFailed.value || !catalog.value) return;
    group.value = dueBatch(catalog.value.cards, now.value);
    if (!group.value.length) {
      closeDialog();
      toast(t("study.none"));
      return;
    }
    index.value = 0;
    outcomes.value = [];
    requests.clear();
    grouped.value = true;
    finished.value = false;
    await nextValid();
  });
}
async function nextValid() {
  retryGroup.value = "next";
  while (!signal.aborted && index.value < group.value.length) {
    const ticket = group.value[index.value];
    if (due.value.some(card => sameTicket(ticket, card))) {
      try {
        if (await loadCard(ticket, false, true)) { retryGroup.value = undefined; return; }
      } catch (e) {
        await refresh();
        if (readFailed.value || due.value.some(card => sameTicket(ticket, card))) throw e;
      }
    }
    index.value++;
  }
  await conclude();
}
async function conclude() {
  retryGroup.value = "summary";
  // 历史与目录分两次读取。期间收到其他窗口的变更或排期修订不一致时，重新核对。
  for (let attempt = 0; attempt < 3; attempt++) {
    const observed = catalog.value;
    const versions = new Map<string, Card>();
    const next = outcomes.value.slice();
    for (const [slot, ids] of requests) {
      if (next[slot] === "answered") continue;
      const id = group.value[slot].edition;
      if (!observed?.cards.some(c => c.edition === id)) continue;
      const result = await api<Wire["Comparison"]>("/api/study/history?edition=" + encodeURIComponent(id), undefined, signal);
      if (result.card.edition !== id) throw new ApiError("study.conflict", {});
      versions.set(id, result.card);
      const mine = result.history.filter(a => a.edition === id && ids.has(a.request_id));
      if (mine.some(a => a.action !== "reveal" && a.status === "scored")) next[slot] = "answered";
      else if (mine.some(a => a.action !== "reveal")) next[slot] = "pending";
      else if (mine.length) next[slot] = "revealed";
    }
    const changed = observed !== catalog.value;
    await refresh();
    if (signal.aborted || readFailed.value) return;
    if (changed || [...versions].some(([id, old]) => {
      const latest = catalog.value?.cards.find(c => c.edition === id);
      return latest?.revision !== old.revision || latest.attempts !== old.attempts;
    })) continue;
    outcomes.value = next;
    finishBatch();
    return;
  }
  throw new Error(t("study.read_failed"));
}
function retryRead() {
  if (retryGroup.value === "summary") return run(async () => {
    await refresh();
    if (!readFailed.value) await conclude();
  });
  if (retryGroup.value === "start") return beginBatch();
  if (retryGroup.value === "next") return run(async () => {
    await refresh();
    if (!readFailed.value) await nextValid();
  });
  return refresh();
}
function finishBatch() {
  retryGroup.value = undefined;
  finished.value = true;
  dispose();
  selected.value = question.value = result.value = undefined;
  retryPayload = undefined;
  scrolling.value?.scrollTo(0, 0);
  heading.value?.focus();
}
function advance(end = false) {
  return run(async () => {
    await refresh();
    if (signal.aborted || readFailed.value) return;
    if (end) return conclude();
    if (current.value && !outcomes.value[index.value] && !end) outcomes.value[index.value] = "skipped";
    finishBatch();
    if (!end) {
      index.value++;
      finished.value = false;
      await nextValid();
    }
  });
}
function open(c: Card, compare = false) {
  return run(() => loadCard(c, compare).then(() => undefined));
}
async function loadCard(c: Card, compare: boolean, checkDue = false) {
    const query = "?edition=" + encodeURIComponent(c.edition);
    const q = await api<Wire["Question"]>("/api/study/question" + query, undefined, signal);
    const r = compare
      ? await api<Wire["Comparison"]>("/api/study/history" + query, undefined, signal)
      : undefined;
    if (signal.aborted) return;
    if (q.card.edition !== c.edition || (r && r.card.edition !== c.edition))
      throw new ApiError("study.conflict", {});
    if (checkDue && (!sameTicket(c, q.card) || !due.value.some(item => sameTicket(c, item)))) {
      await refresh();
      if (readFailed.value) throw new ApiError("study.conflict", {});
      return false;
    }
    dispose();
    finished.value = false;
    selected.value = undefined;
    conflicted.value = false;
    question.value = q;
    result.value = r;
    retryPayload = undefined;
    keyboard.value = false;
    focus.value = Math.floor(q.card.size / 2) * (q.card.size + 1);
    await nextTick();
    if (!canvas.value || signal.aborted) return;
    board = new GoBoard(canvas.value, { onPlay: (p) => void submit("play", p) });
    board.setSize(q.diagram.size);
    board.mode = "review";
    board.setHistory(q.diagram.moves);
    board.setPosition(q.grid, q.diagram.moves[q.diagram.moves.length - 1]?.point ?? null, q.diagram.color);
    paint();
    scrolling.value?.scrollTo(0, 0);
    if (compare || !canAnswer.value) heading.value?.focus();
    else canvas.value.focus({ preventScroll: true });
    return true;
}
function keys(e: KeyboardEvent) {
  if (!question.value || !canAnswer.value || busy.value) return;
  const size = question.value.card.size;
  const p = focus.value;
  switch (e.key) {
    case "ArrowLeft":
      if (p % size) focus.value--;
      break;
    case "ArrowRight":
      if (p % size < size - 1) focus.value++;
      break;
    case "ArrowUp":
      if (p >= size) focus.value -= size;
      break;
    case "ArrowDown":
      if (p + size < size * size) focus.value += size;
      break;
    case "Enter":
    case " ":
      void submit("play", p);
      break;
    default:
      return;
  }
  e.preventDefault();
  keyboard.value = true;
  paint();
}
function showAttempt(comparison: Wire["Comparison"], request: Wire["AttemptRequest"], retry = false) {
  if (signal.aborted) return;
  // 两页可以同时作答，服务端返回的是整份历史，最新一行未必属于本次请求。
  const a = comparison.history.find((item) => item.request_id === request.request_id);
  if (
    !a ||
    comparison.card.edition !== question.value?.card.edition ||
    a.edition !== request.edition ||
    a.revision !== request.revision ||
    a.action !== request.action ||
    a.point !== request.point
  )
    throw new ApiError("study.conflict", {});
  selected.value = a;
  result.value = comparison;
  if (grouped.value) {
    const ids = requests.get(index.value) ?? new Set<string>();
    if (!retry && a.action !== "reveal") { ids.add(a.request_id); requests.set(index.value, ids); }
    const prior = outcomes.value[index.value];
    const outcome = a.action === "reveal" ? "revealed" : a.status === "scored" ? "answered" : "pending";
    if ((!retry || ids.has(a.request_id)) && prior !== "answered" && (!prior || outcome !== "revealed"))
      outcomes.value[index.value] = outcome;
  }
  attempted(a, comparison.card, retry);
  paint();
  scrolling.value?.scrollTo(0, 0);
  heading.value?.focus({ preventScroll: true });
}
function submit(action: Wire["AttemptRequest"]["action"], p: number | null) {
  const c = question.value?.card;
  if (!c || !canAnswer.value) return;
  return run(async () => {
    if (!retryPayload || retryPayload.point !== p || retryPayload.action !== action) {
      retryPayload = {
        edition: c.edition,
        revision: c.revision,
        action,
        point: p,
        request_id: crypto.randomUUID().replace(/-/g, ""),
      };
    }
    if (grouped.value) {
      // 即使响应中断，也按这次发出的标识核实是否真正入库，不因失联重复提交。
      const ids = requests.get(index.value) ?? new Set<string>();
      ids.add(retryPayload.request_id);
      requests.set(index.value, ids);
    }
    showAttempt(await command("/api/study/attempts", retryPayload, signal), retryPayload);
  });
}
async function toggleDelete(c: Card, show: boolean) {
  removing.value = show ? c.edition : "";
  await nextTick();
  if (!signal.aborted) document.getElementById(show ? "cancel-study-delete" : "delete-" + c.edition)?.focus();
}
function manage(c: Card, action: Wire["Manage"]["action"]) {
  return run(async () => {
    await command("/api/study/manage", { edition: c.edition, action, confirm: action === "delete" }, signal);
    await changed();
    if (action === "reanalyze") {
      note.value = t("study.updated");
      tab.value = "all";
    }
    if (action === "restore") tab.value = "all";
  });
}
function retry(attempt: Wire["Attempt"]) {
  if (!sameRevision.value || conflicted.value) return;
  return run(async () => {
    selected.value = undefined;
    paint();
    try {
      const reply = await command("/api/study/retry", { request_id: attempt.request_id }, signal);
      showAttempt(reply, attempt, true);
    } catch (e) {
      if (!signal.aborted) note.value = t("study.retry_failed");
      throw e;
    }
  });
}
function saveFile() {
  return run(async () => {
    const data = await api<Wire["StudyExport"]>("/api/study/export", undefined, signal);
    const link = document.createElement("a");
    link.download = "IfGo-study.json";
    link.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });
}
function readFile() {
  const input = file.value;
  const selected = input?.files?.[0];
  if (!selected) return;
  input!.value = "";
  return run(async () => {
    const data = JSON.parse(await selected.text());
    await command("/api/study/import", data, signal);
    await changed();
    tab.value = "all";
  });
}
</script>

<template>
  <section class="study">
    <div class="study-head">
      <h2 ref="heading" tabindex="-1">{{ grouped && group.length ? (finished || index >= group.length ? t("batch.wrap") : t("batch.step", { n: index + 1, total: group.length })) : t("study.title") }}</h2>
      <UiButton v-if="grouped && !finished" id="batch-end" :disabled="busy" @click="advance(true)">{{ t("batch.end") }}</UiButton>
      <UiButton v-if="grouped ? finished : current" :disabled="busy" id="study-list" @click="list">{{ t("study.back") }}</UiButton>
      <UiButton id="dlg-close" @click="closeDialog">{{ t("study.close") }}</UiButton>
    </div>
    <StudyClock :model="model" :resume="actions.resume" />
    <div v-if="readonlyNote" class="study-readonly" role="status">{{ readonlyNote }}</div>
    <div class="study-scroll" ref="scrolling">
      <p v-if="error" class="study-error" role="alert">{{ error }}</p>
      <p v-if="note || busy" role="status">
        {{ busy ? t(question && !result ? "study.sending" : "study.working") : note }}
      </p>
      <div v-if="readFailed || (grouped && retryGroup && !busy)" class="study-error" role="alert">
        {{ t("study.read_failed") }}
        <UiButton id="study-refresh" :disabled="busy" @click="retryRead">{{ t("study.refresh") }}</UiButton>
      </div>
      <section v-if="grouped && finished" class="study-empty">
        <p id="batch-total">{{ t("batch.total", summary) }}</p>
        <p v-if="!readFailed">{{ t("batch.count", { n: due.length }) }}</p>
        <UiButton v-if="!readFailed && due.length" id="batch-more" variant="primary" :disabled="busy" @click="beginBatch">
          {{ t("batch.more") }}
        </UiButton>
      </section>
      <template v-else-if="!grouped && !current && catalog && !readFailed">
        <UiButton id="study-week" variant="toggle" :pressed="weekly" :disabled="busy" @click="weekly=!weekly">
          {{ t(weekly ? "study.back" : "week.title") }}
        </UiButton>
        <WeeklyView v-if="weekly" :cards="catalog.cards" :now="now" :busy="busy" @practice="c=>open(c)" />
        <template v-else>
        <div class="study-actions">
          <UiButton
            variant="toggle"
            id="study-due"
            :pressed="tab === 'due'"
            @click="
              tab = 'due';
              removing = '';
            "
          >
            {{ t("study.due") }} · {{ due.length }}
          </UiButton>
          <UiButton
            variant="toggle"
            id="study-all"
            :pressed="tab === 'all'"
            @click="
              tab = 'all';
              removing = '';
            "
          >
            {{ t("study.all") }}
          </UiButton>
          <UiButton
            variant="toggle"
            :pressed="tab === 'archived'"
            @click="
              tab = 'archived';
              removing = '';
            "
          >
            {{ t("study.archived") }}
          </UiButton>
        </div>
        <div v-if="!rows.length && !busy" class="study-empty">
          <template v-if="!catalog.cards.length">
            <p>{{ t("study.empty") }}</p>
            <UiButton variant="primary" id="study-review" @click="goReview">
              {{ t("study.go_review") }}
            </UiButton>
          </template>
          <template v-else-if="tab === 'archived'">
            {{ t("study.no_archive") }}
          </template>
          <template v-else-if="!active.length">
            <p>{{ t("study.all_archived") }}</p>
            <UiButton id="study-show-archived" @click="tab = 'archived'">
              {{ t("study.view_archive") }}
            </UiButton>
          </template>
          <template v-else-if="next">
            <b>{{ t(complete ? "study.complete" : "study.none") }}</b>
            <p>{{ t("study.next", { date: studyTime(next.due) }) }}</p>
            <UiButton id="study-early" @click="tab = 'all'">{{ t("study.early") }}</UiButton>
            <small>{{ t("study.early_note") }}</small>
          </template>
        </div>
        <p v-else-if="tab === 'all' && next" class="study-early-note">{{ t("study.early_note") }}</p>
        <article v-for="c in rows" :key="c.edition" class="study-row">
          <div>
            <b>{{ stone(c.color) }} · {{ t("study.number", { n: c.n }) }}</b>
            <small>{{ info(c) }}</small>
            <em>{{ scheduleText(c, now) }}</em>
          </div>
          <div v-if="removing === c.edition" class="study-actions">
            <strong>{{ t("study.warning") }}</strong>
            <UiButton id="cancel-study-delete" @click="toggleDelete(c, false)">
              {{ t("study.cancel") }}
            </UiButton>
            <UiButton variant="danger" :disabled="busy" @click="manage(c, 'delete')">
              {{ t("study.delete") }}
            </UiButton>
          </div>
          <div v-else class="study-actions">
            <UiButton
              v-if="c.active && !c.archived"
              class="study-start"
              variant="primary"
              :disabled="busy"
              @click="open(c)"
            >
              {{ t(c.due > now ? "study.early" : "study.start") }}
            </UiButton>
            <UiButton :disabled="busy" class="study-history" @click="open(c, true)">
              {{ t("study.history") }}
            </UiButton>
            <UiButton v-if="!c.archived && !c.active" :disabled="busy" @click="manage(c, 'activate')">
              {{ t("study.activate") }}
            </UiButton>
            <UiButton v-if="c.active && !c.archived" :disabled="busy" @click="manage(c, 'reanalyze')">
              {{ t("study.reanalyze") }}
            </UiButton>
            <UiButton v-if="c.active" :disabled="busy" @click="manage(c, c.archived ? 'restore' : 'archive')">
              {{ t(c.archived ? "study.restore" : "study.archive") }}
            </UiButton>
            <UiButton
              v-if="c.archived && c.active"
              :disabled="busy"
              variant="danger"
              :id="'delete-' + c.edition"
              @click="toggleDelete(c, true)"
            >
              {{ t("study.delete") }}
            </UiButton>
          </div>
        </article>
        <details class="study-transfer">
          <summary>{{ t("study.transfer") }}</summary>
          <p>{{ t("study.privacy") }}</p>
          <div class="study-actions">
            <UiButton :disabled="busy || !catalog?.cards.length" @click="saveFile">
              {{ t("study.export") }}
            </UiButton>
            <UiButton :disabled="busy || !!catalog?.cards.length" @click="file?.click()">
              {{ t("study.import") }}
            </UiButton>
            <input type="file" hidden ref="file" accept=".json" @change="readFile" />
          </div>
        </details>
        </template>
      </template>
      <div v-else-if="question && current" class="study-work">
        <div class="board-frame">
          <canvas
            ref="canvas"
            id="study-board"
            :tabindex="canAnswer ? 0 : -1"
            :aria-label="canAnswer ? t('study.to_play', { side: stone(current.color) }) : t('study.readonly')"
          ></canvas>
        </div>
        <div class="study-aside">
          <h3>{{ stone(current.color) }} · {{ t("study.number", { n: current.n }) }}</h3>
          <UiButton v-if="grouped && !result" id="batch-skip" :disabled="busy || readFailed" @click="advance()">
            {{ t("batch.skip") }}
          </UiButton>
          <template v-if="!result && canAnswer">
            <small>{{ info(current) }}</small>
            <p>{{ t("study.to_play", { side: stone(current.color) }) }}</p>
            <small v-if="schedule && schedule.due > now">{{ t("study.early_note") }}</small>
            <b v-if="keyboard" aria-live="polite">{{ point(focus) }}</b>
            <div class="study-actions">
              <UiButton id="study-pass" :disabled="busy" @click="submit('pass', null)">
                {{ t("rv.pass_move") }}
              </UiButton>
              <UiButton id="study-reveal" :disabled="busy" @click="submit('reveal', null)">
                {{ t("study.reveal") }}
              </UiButton>
            </div>
          </template>
          <template v-else-if="result && feedback">
            <Impact :feedback="feedback" :status="scoreStatus" />
            <small
              v-if="!conflicted && sameRevision && (selected?.status === 'unscored' || selected?.status === 'interrupted')"
            >
              {{ t("study.try_later") }}
            </small>
            <small v-if="sameRevision && selected?.action === 'reveal'">{{ t("study.revealed") }}</small>
            <small v-if="sameRevision && selected?.status === 'scored' && !selected.advanced">
              {{ t("study.advanced_no") }}
            </small>
            <em v-if="available && schedule && grouped">{{ scheduleText(schedule, now) }}</em>
            <div class="study-actions">
              <UiButton v-if="grouped" id="batch-next" variant="primary" :disabled="busy || readFailed" @click="advance()">
                {{ t(index + 1 < group.length ? "practice.next" : "batch.wrap") }}
              </UiButton>
              <UiButton
                v-if="!conflicted && sameRevision && (selected?.status === 'unscored' || selected?.status === 'interrupted')"
                :disabled="busy"
                id="study-retry"
                @click="retry(selected)"
              >
                {{ t("study.retry") }}
              </UiButton>
              <UiButton
                v-if="available && schedule"
                :disabled="busy"
                id="study-again"
                :variant="grouped ? undefined : 'primary'"
                @click="open(schedule)"
              >
                {{ t("study.again") }}
              </UiButton>
            </div>
            <em v-if="available && schedule && !grouped">{{ scheduleText(schedule, now) }}</em>
            <ComparisonTable
              :feedback="feedback"
              :source="
                analysisSource(result.answer.model, result.answer.visits) + ' · ' + result.answer.backend
              "
            />
            <h4>{{ t("study.compare") }}</h4>
            <small>{{ info(current) }}</small>
            <AttemptHistory
              :result="result"
              :selected="selected"
              :busy="busy"
              :readonly="!sameRevision || conflicted"
              @retry="retry"
            />
          </template>
          <small v-if="sameRevision">{{ t("study.note") }}</small>
        </div>
      </div>
    </div>
  </section>
</template>

<style>
#dialog:has(.study) {
  width: min(980px, 95vw);
  display: flex;
  overflow: hidden;
  padding: 0;
}
#dialog:has(.study-work) {
  height: min(90dvh, 840px);
}
.study {
  width: 100%;
  display: flex;
  flex-direction: column;
  overflow-wrap: anywhere;
  line-height: 1.55;
  --study-pad: clamp(14px, 2vw, 26px);
}
.study-scroll {
  overflow: auto;
  padding: 0 var(--study-pad) var(--study-pad);
  scrollbar-width: thin;
}
.study-head,
.study-actions,
.study-row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.study-head {
  padding: var(--study-pad) var(--study-pad) 14px;
}
.study .study-head h2 {
  margin: 0 auto 0 0;
}
.study-row,
.study-attempt,
.study-transfer {
  border-top: 1px solid var(--panel-edge);
  padding-block: 13px;
}
.study-row {
  justify-content: space-between;
}
.study-row .study-actions {
  margin: 0;
}
.study-actions,
.study-empty,
.study p,
.study h4 {
  margin-block: 12px;
}
.study-empty {
  background: var(--soft);
  padding: 24px;
  border-radius: 10px;
}
.study-empty p:first-child {
  margin-top: 0;
}
.study-empty small {
  margin-top: 10px;
}
.study-early-note {
  font-size: 14px;
  color: var(--ink-dim);
}
.study em,
.study small {
  display: block;
  color: var(--ink-dim);
  font-size: 13px;
}
.study em {
  color: var(--jade);
  font-style: normal;
  font-weight: 600;
  margin-bottom: 8px;
}
.study .btn {
  min-height: var(--control-height);
  padding: 7px 11px;
  white-space: normal;
}
.study-work {
  display: grid;
  gap: 24px;
  grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);
}
.study-work .board-frame {
  min-width: 0;
  width: 100%;
  max-width: min(64dvh, max(280px, 100dvh - 262px));
  margin-inline: auto;
  align-self: start;
}
.study-aside {
  min-width: 0;
}
.study-aside h3 {
  font: 600 22px var(--serif);
  margin-top: 8px;
}
.study-error {
  color: var(--red);
}
.study-readonly {
  margin: 0 var(--study-pad) 12px;
  padding: 8px 12px;
  border-left: 3px solid var(--jade);
  background: var(--soft);
}
.study-transfer summary {
  cursor: pointer;
}
@media (max-width: 700px) {
  .study-work {
    grid-template-columns: minmax(0, 1fr);
    gap: 10px;
  }
  .study-aside h3 {
    margin: 0;
    font-size: 19px;
  }
  .study .study-head h2 {
    font-size: 18px;
  }
  .study-head {
    gap: 6px;
    padding-block: 10px;
  }
  .study-actions .btn,
  .study-clock .btn,
  .study-empty .btn {
    min-height: 44px;
  }
  .study-aside .study-actions .btn {
    flex: 1;
  }
}
</style>
