import { isScreen, showScreen, viewOwner, navigation } from "../app/ports";
import { untilExit, viewSlot } from "../app/lifetime";
import { versionHeaders } from "../build";
/** 复盘页：棋谱回放 + 胜率曲线 + AI 逐手分析 + 形势回看 + AI 推荐/接管试下。 */

import { replay, ReplayProjection } from "../domain/replay";
import { publishedAnalysis } from "../features/review/state";
import { api, command, ApiError, onWs } from "../api";
import { carryReviewHints, preferReviewBasis, streamPositionHints } from "../hint-history";
import { reviewQuickHint } from "../review-quick";
import { HintPanel, type HintLabels } from "../hint-panel";
import { lossText, rateText, winrateChange } from "../hint-style";
import { assessMove, topPick } from "../move-grade";
import type { ReviewPosition } from "../features/review/useReviewNavigation";
import { GoBoard } from "../board";
import { paintBowl } from "../board-art";
import { kit } from "../kit";
import { Practice } from "../practice";
import { mountSidebar } from "../features/review/sidebar";
import { taskView, type Sidebar } from "../features/review/sidebar-view";
import { shallowReactive } from "vue";
import { errPayloadText, errText, t } from "../i18n";
import type {
  PositionHints,
  RecordDetail,
  WsEvent,
} from "../types";
import { coordName } from "../domain/format";
import { toast } from "../ui/dialog";
import { acceptGame, protect } from "../session";
import { leaveImportView } from "../record-import";

import { createAnalysisController } from "../features/review/analysis-controller";
import { createHintController } from "../features/review/hint-controller";
import { createTakeover } from "../features/review/takeover";
import { createRecordLoader } from "../features/review/record-loader";
import { createCursor, CURSOR_KEY, readCursor } from "../features/review/cursor";
import { firstState, type FirstState } from "../features/review/practice-entry";
import { ReviewFlow } from "../features/review/flow";
import type { ReportContext } from "../features/review/useStrength";
import type { KeyMove } from "../key-moves";

const flow = new ReviewFlow();
const BLACK = 1;

const view = viewSlot<{
  board: GoBoard;
  panel: HintPanel;
  practice: Practice;
  sidebar: Sidebar;
}>();
const projection = new ReplayProjection();
let lastGrid: Int8Array | null = null;
window.addEventListener("ifgo-kit", () => drawBowl(), { signal: untilExit });

function drawBowl(): void {
  const bowl = document.getElementById("rv-bowl") as HTMLCanvasElement | null;
  if (!bowl || !flow.detail) return;
  const side = flow.curIdx ? 3 - flow.detail.moves[flow.curIdx - 1].color : flow.detail.initial_player;
  paintBowl(bowl, kit, side ?? BLACK);
}
function visible(): boolean {
  return isScreen("review");
}

const { schedule, flushCursor } = createCursor((cursor) => {
  void fetch("/api/records/cursor", {
    method: "POST", keepalive: true, signal: untilExit,
    headers: { ...versionHeaders, "Content-Type": "application/json" },
    body: JSON.stringify(cursor),
  }).then((r) => {
    if (!r.ok) toast(t("err.cursor_failed"), true);
  }).catch(() => toast(t("err.cursor_failed"), true));
}, () => untilExit.aborted);

export function currentReview() {
  return readCursor(flow.detail, flow.curIdx, () => sessionStorage.getItem(CURSOR_KEY));
}

window.addEventListener("pagehide", flushCursor, { signal: untilExit });

const missingFiles = new Set<string>();

export function hasReviewSource(file: string): boolean {
  return !missingFiles.has(file);
}

type ReviewTab = "live" | "keys" | "chart";
export interface ReviewModel {
  first: FirstState | null;
  report: ReportContext | null;
  strength: ReportContext | null;
  hints: boolean;
  territory: boolean;
  tab: ReviewTab;
  disabled: boolean;
  canTakeover: boolean;
  black: string;
  white: string;
  turn: string;
  hasRecord: boolean;
  stale: boolean;
  position: ReviewPosition;
  navigate: (target: number) => void;

  meta: string;
  marks: string;
  move: ReturnType<typeof describeMove>;
}
export const reviewModel = shallowReactive<ReviewModel>({
  first: null,
  report: null,
  strength: null,
  hints: false,
  territory: false,
  tab: "live",
  disabled: true,
  canTakeover: false,
  black: "",
  white: "",
  turn: "",
  hasRecord: false,
  stale: false,
  position: { moves: [], index: 0, locked: true, analysis: null },
  navigate: goto,
  meta: "",
  marks: "",
  move: undefined,
});
const { projectJob, acceptSnapshot, syncReview, startAnalysis, reloadAnalysis } = createAnalysisController(flow, {
  api, command, visible, toast, errText, errPayloadText, t, render, updateButtons,
});
const clearBoard = () => view.current.board.setHints(null);
const { cancelSubscription, fetchHint, syncHints, playedMove } = createHintController(flow, {
  ApiError, errText, toast, streamPositionHints, reviewQuickHint, render, visible, clearBoard,
  enabled: () => reviewModel.hints,
  closePanel: () => view.current.panel.close(),
});
const { doTakeover } = createTakeover(flow, {
  command, protect, acceptGame, viewOwner, carryReviewHints, visible, t, toast, errText,
  updateButtons, showPlay: () => showScreen("play"),
});
const { load, invalidateReads } = createRecordLoader(flow, {
  visible, api, ApiError, errText, toast, projectJob, missingFiles, currentReview,
  updateButtons, cancelSubscription, reapplyReview, startAnalysis, clearBoard,
  clearPanel: () => view.current.panel.update(null),
  restoreView() {
    reapplyReview(true);
    syncHints();
    void syncReview(true);
  },
  beforeLoad() { reviewModel.first = null; outdatedReport = null; reviewModel.report = null; flushCursor(); view.current.practice.close(); },
  loadedEvent() {
    if (reviewModel.first) reviewModel.first = { ...reviewModel.first, loading: false };
    window.dispatchEvent(new Event("review-loaded"));
  },
  leave: () => showScreen("menu", "records"),
  forget() {
    reviewModel.hasRecord = false;
    try { sessionStorage.removeItem(CURSOR_KEY); } catch { /* 浏览器可能限制存储 */ }
  },
});

function chooseTab(tab: ReviewTab) {
  if (!visible()) return;
  reviewModel.tab = tab;
  document.getElementById("screen-review")!.scrollTop = 0;
}
let outdatedReport: ReviewFlow["detail"] = null;

async function rereadReport() {
  const old = flow.detail;
  if (!visible() || flow.loading || !old) return;
  const file = old.file;
  const current = viewOwner();
  const request = flow.loadRequest;
  const result = await reloadAnalysis();
  if (!current() || !visible() || request !== flow.loadRequest || flow.loading || !result) return;
  if (result === "replaced") {
    await load(file, flow.curIdx, old.record_version);
    if (!current() || flow.detail === old || flow.detail?.file !== file || flow.loading) return;
  }
  outdatedReport = null;
  reviewModel.report = reportContext();
}

export const reviewActions = {
  tab: chooseTab,
  chooseFirst(side: number) {
    if (reviewModel.first && !flow.loading) {
      reviewModel.first = { ...reviewModel.first, side };
      updateButtons();
    }
  },
  firstControl() {
    if (!reviewModel.first || flow.loading) return;
    if (flow.publishing) return;
    if (flow.publishFailed) void reloadAnalysis();
    else if (flow.reviewFailed || !flow.reviewRunning) void startAnalysis(false, "resume");
    else if (flow.reviewRunning) void startAnalysis(false, flow.queueState === "paused" ? "resume" : "pause");
  },
  watchFirst() { reviewModel.first = null; updateButtons(); },
  report() {
    if (!visible() || reviewModel.disabled || !flow.detail ||
        document.querySelector("#screen-review.viewing-pv,dialog[open]")) return;
    if (outdatedReport === flow.detail) void rereadReport();
    else reviewModel.report = reportContext();
  },
  staleReport() { outdatedReport = flow.detail; },
  rereadReport,
  closeReport() { reviewModel.report = null; },
  visit(source: ReportContext, question: KeyMove, list: KeyMove[], retry: boolean) {
    if (!visible() || flow.loading || !source.record.analysis || source.state !== "done" ||
        source.record.analysis !== flow.detail?.analysis ||
        source.record.analysis_revision !== flow.detail.analysis_revision ||
        flow.reviewRunning || flow.reviewFailed) return;
    if (retry) view.current.practice.fromReport(question, source.record.analysis, list);
    else goto(question.n);
  },
  back: () => showScreen("menu", navigation.fromLibrary ? "records" : "engine"),
  takeover: () => {
    if (visible()) void doTakeover();
  },
  territory() {
    if (!visible() || reviewModel.disabled) return;
    reviewModel.territory = !reviewModel.territory;
    render();
  },
  hints() {
    if (!visible() || reviewModel.disabled) return;
    reviewModel.hints = !reviewModel.hints;
    chooseTab("live");
    if (reviewModel.hints) void fetchHint();
    else {
      cancelSubscription();
      flow.hintData = null;
      flow.hintStatus = null;
      view.current.board.setHints(null);
      render();
    }
  },
};
export type ReviewActions = typeof reviewActions;

let filter: ReturnType<Practice["currentFilter"]> | undefined;

export function releaseReview(): void {
  const { board, panel, practice, sidebar } = view.detach();
  filter = practice.currentFilter();
  practice.close();
  sidebar.dispose();
  board.dispose();
  panel.dispose();
}

export function initReview(labels: HintLabels): void {
  lastGrid = null;
  const signal = view.signal;
  const root = document.getElementById("screen-review")!;
  const board: GoBoard = new GoBoard(document.getElementById("rv-canvas") as HTMLCanvasElement, {
    onHover: (point) => panel.hover(point),
    onPlay: (point) => void doTakeover(point),
  });
  const panel: HintPanel = new HintPanel(
    root,
    board,
    labels,
    () => ({ file: flow.detail!.file, record_version: flow.detail!.record_version }),
    renderMoveInfo,
  );
  board.mode = "review";
  board.clickableColor = null;

  const $ = (id: string) => document.getElementById(id)!;
  const sidebar = mountSidebar($("rv-task"), $("rv-keys"), (action) => {
    if (signal.aborted) return;
    if (action === "rv-analyze") void startAnalysis(true);
    else if (action === "rv-pause") void startAnalysis(false, flow.queueState === "paused" ? "resume" : "pause");
    else {
      if (flow.reviewRunning && flow.queueState !== "paused") void startAnalysis(false, "current");
      if (!reviewModel.hints) reviewActions.hints();
      else syncHints();
    }
  });
  const practice = new Practice($("rv-keys"), sidebar, replay, goto, () => panel.close(), signal, filter);
  view.attach({ board, panel, practice, sidebar });
  // 已载入棋谱时恢复显示（首帧或语言切换后）
  if (flow.detail) reapplyReview(true);
  updateButtons();
}

window.addEventListener(
  "open-review",
  (e) => {
    leaveImportView();
    const source = (e as CustomEvent<string | { file: string; first: true; target?: number; side?: number; version?: string; analysis?: string } | { file: string; recent: true; moves: number; version: string; analysis: string } | { file: string; moves: number; version?: string }>).detail;
    if (navigation.fromLibrary !== (typeof source === "string" ? source : source.file)) navigation.fromLibrary="";
    if (typeof source === "string") void load(source);
    else if ("first" in source) {
      const pending = load(source.file, 0, undefined, r => !source.version ||
        (r.record_version === source.version && (!source.analysis || r.analysis_revision === source.analysis)));
      const request = flow.loadRequest;
      const old = flow.detail;
      reviewModel.first = { file: source.file, loading: true, side: source.side, target:source.target, revision:source.analysis };
      void pending.then(() => {
        if (request === flow.loadRequest && flow.detail === old) reviewModel.first = null;
      });
    }
    else if ("recent" in source) void load(source.file, source.moves, source.version,
      r => r.record_version === source.version && r.analysis_revision === source.analysis);
    else if ("version" in source) void load(source.file, source.moves, source.version ?? "");
    else if (flow.detail?.file === source.file && !flow.loading) goto(source.moves);
    else void load(source.file, source.moves);
  },
  { signal: untilExit },
);

onWs((ev: WsEvent) => {
  // 换谱时仍须立即使旧实例的实时结果失效。失败重绘不能恢复旧归属。
  if (ev.type === "engine_restarted") flow.invalidateEngine();
  if (!flow.detail || flow.loading || !visible()) return;
  if (ev.type === "engine" || ev.type === "engine_restarted") {
    if (ev.type === "engine_restarted") render();
    // 首次 GPU 调优可能晚于首报时限，启用中的推荐在引擎就绪后恢复。
    if (ev.engine.available && reviewModel.hints && !flow.activeHint && !flow.hintData) void fetchHint();
    return;
  }
  if (
    ev.type === "review_status" ||
    ev.type === "review_progress" ||
    ev.type === "review_done" ||
    ev.type === "review_error"
  )
    acceptSnapshot(ev.job, ev);
});

window.addEventListener("ifgo-reconnected", () => void syncReview(), { signal: untilExit });
window.addEventListener(
  "ifgo-instance",
  () => {
    flow.activeJob = null;
    flow.publishedJob = undefined;
    flow.controlSerial++;
    flow.invalidateEngine();
    if (flow.detail && visible()) {
      flow.analysis = publishedAnalysis(flow.detail);
      flow.reviewProgress = null;
      flow.reviewRunning = false;
      render();
      void syncReview();
    }
  },
  { signal: untilExit },
);

export async function activateReview(): Promise<void> {
  view.current.panel.syncRecent();
  if (!flow.detail && !flow.loading) {
    const request = flow.loadRequest;
    const list = await api<{ file: string }[]>("/api/records", undefined, flow.reads.signal).catch(() => []);
    if (list.length && visible() && !flow.detail && !flow.loading && request === flow.loadRequest) await load(list[0].file);
    return;
  }
  if (flow.detail && !flow.loading) {
    if (flow.reviewRunning) void syncReview();
    else void startAnalysis();
  }
  if (reviewModel.hints) syncHints();
}

export function deactivateReview(): void {
  reviewModel.first = null;
  reviewModel.report = null;
  invalidateReads();
  flow.loading = false;
  if (flow.activeJob) projectJob(flow.activeJob);
  else flow.reviewRunning = false;
  flushCursor();
  view.current.practice.close();
  view.current.panel.close();
  cancelSubscription();

  if (flow.hintData?.thinking) flow.hintData = null;
}

/** 语言切换后恢复复盘页显示（名称/meta/游标/曲线）。 */
function reapplyReview(rebuilding = false): void {
  if (!flow.detail) return;
  if (view.current.board.size !== flow.detail.size) view.current.board.setSize(flow.detail.size);
  reviewModel.black = flow.detail.black;
  reviewModel.white = flow.detail.white;
  const meta = [
    t("board.lines", { n: flow.detail.size }),
    t("rv.komi", {
      komi: flow.detail.komi,
      result: !flow.detail.result || flow.detail.result === "?" ? t("menu.unknown") : flow.detail.result,
    }),
    flow.detail.date ? flow.detail.date : t("rv.total_moves", { n: flow.detail.moves.length }),
  ];
  reviewModel.meta = meta.filter(Boolean).join(" · ");
  reviewModel.marks = t(
    flow.detail.takeover_with_move && flow.detail.record_version ? "review.marks" : "rv.try_move_restart",
  );
  // 切换语言只重绘新节点，不重写游标或改变推荐的网络订阅。
  if (rebuilding) render();
  else goto(flow.curIdx);
}

function reportContext(): ReportContext {
  return {
    record: { ...flow.detail! },
    state: flow.reviewFailed ? "error" : flow.reviewRunning ? flow.queueState : "done",
    progress: flow.reviewProgress,
    job: flow.activeJob?.job_id,
    filter: view.current.practice.currentFilter().side,
  };
}

let checkingFirst: FirstState | null = null;

async function confirmFirst(entry: FirstState): Promise<void> {
  // 棋手选色之前可能已经换谱。实际弹题前做最后一次只读校验，进度更新共用本次读取。
  const record = flow.detail!;
  const job = flow.activeJob?.job_id;
  const order = flow.controlSerial;
  const pending = { ...entry, checking:true, failed:false };
  checkingFirst = reviewModel.first = pending;
  const current = () => visible() && reviewModel.first === pending && record === flow.detail;
  try {
    const fresh = await api<RecordDetail>("/api/records/" + encodeURIComponent(record.file), undefined, flow.reads.signal);
    if (!current()) return;
    if (fresh.file !== record.file || fresh.record_version !== record.record_version) {
      reviewModel.first = { ...entry, changed:true };
    } else if (order !== flow.controlSerial || job !== flow.activeJob?.job_id || flow.publishing) {
      reviewModel.first = entry;
    } else if (!flow.reviewRunning && fresh.analysis_revision !== record.analysis_revision) {
      reviewModel.first = { ...entry, changed:true };
    } else {
      reviewModel.first = firstState(flow, entry, (side, tentative) =>
        view.current.practice.startFirst(side, tentative, entry.target));
    }
  } catch(e) {
    if (current()) {
      reviewModel.first = { ...entry, failed:true, checking:false, running:false };
      flow.publishFailed = true;
      toast(errText(e), true);
    }
  } finally {
    if (checkingFirst === pending) checkingFirst = null;
    if (visible() && flow.detail === record && reviewModel.first !== pending) updateButtons();
  }
}

function updateButtons(): void {
  // 退出可能先于试下接管的请求收尾，旧组件已卸载。
  if (untilExit.aborted) return;
  if (reviewModel.first && reviewModel.first !== checkingFirst && !reviewModel.first.changed &&
      !reviewModel.first.loading && visible() && !flow.loading && flow.detail) {
    const entry = reviewModel.first;
    const next = firstState(flow, entry, (side) => view.current.practice.hasFirst(side, entry.target));
    if (next) reviewModel.first = next;
    else void confirmFirst(entry);
  }
  const disabled = !flow.detail || flow.loading || flow.takeoverPending;
  reviewModel.position = { moves: flow.detail?.moves ?? [], index: flow.curIdx, analysis: flow.analysis, locked: !flow.detail || flow.loading || !!reviewModel.first };
  reviewModel.disabled = disabled;
  reviewModel.strength = disabled ? null : reportContext();
  if (reviewModel.report) reviewModel.report = reviewModel.strength;
  reviewModel.canTakeover = !disabled && !!flow.detail?.record_version;
  view.current.sidebar.task(
    taskView({
      disabled,
      running: flow.reviewRunning,
      failed: flow.reviewFailed,
      status: flow.queueState,
      eta: flow.eta,
      analysis: flow.analysis,
      progress: flow.reviewProgress,
    }),
  );
}

function goto(n: number): void {
  if (untilExit.aborted || !flow.detail || flow.loading) return;
  const max = flow.detail.moves.length;
  const next = Math.max(0, Math.min(max, n));
  if (next !== flow.curIdx) {
    view.current.panel.close();
    flow.liveOwnership = null;
  }
  flow.curIdx = next;
  if (flow.detail.record_version) schedule(flow.detail.file, flow.detail.record_version, next);
  try {
    sessionStorage.setItem(CURSOR_KEY, JSON.stringify(currentReview()));
  } catch {
    /* 仅保留内存进度 */
  }
  render();
  syncHints();
}

function render(): void {
  if (!flow.detail) return;
  reviewModel.stale = reviewModel.hints && flow.quickStale;
  reviewModel.hasRecord = true;
  view.current.practice.update(flow.detail, flow.analysis, flow.curIdx);
  if (!reviewModel.hints) drawBowl();
  const grid = projection.at(flow.detail, flow.curIdx);
  const last = flow.detail.moves[flow.curIdx - 1];
  const first = flow.detail.initial_player ?? flow.detail.moves[0]?.color ?? BLACK;
  const toPlay = last ? 3 - last.color : first;
  reviewModel.turn =
    flow.curIdx === flow.detail.moves.length
      ? t("rv.position_end")
      : t("rv.turn", { color: t(toPlay === BLACK ? "stone.black" : "stone.white"), n: flow.curIdx + 1 });
  view.current.board.clickableColor = flow.detail.takeover_with_move && flow.detail.record_version ? toPlay : null;
  if (grid !== lastGrid) {
    view.current.board.setHistory(flow.detail.moves, flow.curIdx);
    view.current.board.setPosition(grid, last?.point ?? null, toPlay);
    lastGrid = grid;
  }

  // 当前手有整谱结果时以它为准。实时归属仅用于显示，不回写胜率曲线。
  const ownership = flow.analysis?.positions[flow.curIdx]?.ownership ?? flow.liveOwnership;
  const current =
    reviewModel.hints && flow.hintData?.move_count === flow.curIdx
      ? { ...flow.hintData, played: playedMove(flow.hintData) }
      : null;
  const prior = flow.analysis?.positions[flow.curIdx - 1];
  if (current?.previous) current.previous = preferReviewBasis(flow.detail, flow.curIdx, current.previous, flow.analysis);
  if (
    prior &&
    current?.previous &&
    typeof current.previous.before === "string" &&
    (flow.curIdx < 2 || flow.detail.moves[flow.curIdx - 2].color !== current.previous.color)
  ) {
    current.previous = { ...current.previous, before: prior };
  }
  view.current.board.setHints(current, reviewModel.territory ? ownership : null, current?.played);

  const key =
    flow.hintStatus === "error"
      ? "rv.hint_failed"
      : flow.hintStatus === "loading"
        ? "rv.hint_loading"
        : "rv.hint_empty";
  view.current.panel.update(
    current,
    reviewModel.hints && !current ? t(key) : "",
    reviewModel.hints && flow.hintStatus === "loading",
  );
  updateButtons();
}

/** 右栏与左栏上一手使用同一份可见报告（含冻结的变化图）。关闭推荐后使用整谱前后局面。 */
function renderMoveInfo(hint: PositionHints | null): void {
  reviewModel.move = describeMove(hint);
}
function describeMove(hint: PositionHints | null) {
  if (!flow.detail || flow.loading) return;
  const { size } = flow.detail;
  const coord = (point: number | null) => (point === null ? t("rv.pass_move") : coordName(point, size));
  const origin = hint ? t("review.live") : t("review.full");
  const after = hint ?? flow.analysis?.positions[flow.curIdx];
  const before = hint?.previous?.before ?? flow.analysis?.positions[flow.curIdx - 1];
  if (flow.curIdx === 0 && after) {
    const best = topPick(after);
    return {
      kind: "start" as const,
      origin,
      grade: "",
      text: t("rv.initial", { p: (after.winrate_black * 100).toFixed(1) }),
      best: best ? coord(best.point) : "—",
    };
  }
  if (!before || typeof before === "string" || !after) {
    const key =
      before === "failed" || before === "stale"
        ? "hint.previous_failed"
        : flow.analysis || hint
          ? "rv.position_pending"
          : "rv.not_analyzed";
    return { kind: "empty" as const, origin, grade: "", text: t(key) };
  }
  const { color, point } = flow.detail.moves[flow.curIdx - 1];
  const sameSide = flow.curIdx > 1 && flow.detail.moves[flow.curIdx - 2].color === color;
  const result = sameSide ? null : assessMove(before, after, point, color);
  const best = sameSide ? null : topPick(before);
  const bestRate = best?.winrate_black == null ? "" : ` (${rateText(best.winrate_black, color)})`;
  const grade = result ? t(`hint.grade_${result.grade}`) : "—";
  const change = winrateChange(before.winrate_black, after.winrate_black, color);
  const lead = t("rv.lead", {
    who: t(after.score_lead_black >= 0 ? "stone.black" : "stone.white"),
    x: Math.abs(after.score_lead_black).toFixed(1),
  });
  return {
    kind: "move" as const,
    origin,
    grade: result?.grade ?? "",
    gradeLabel: grade,
    caption: t("rv.move_n_color", { n: flow.curIdx, color: t(color === BLACK ? "stone.black" : "stone.white") }),
    point: coord(point),
    rate: t("rv.pos_winrate", { p: (after.winrate_black * 100).toFixed(1) }),
    lead,
    change: t("rv.winrate_drop", { p: change }),
    loss: result && result.grade !== "preferred" ? lossText(result) : "",
    best: result?.grade !== "preferred" && best ? coord(best.point) : "",
    bestRate,
  };
}
