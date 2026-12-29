import type { RecordDetail, ReviewAnalysis, ReviewQuickHint, ReviewSnapshot, PositionHints } from "../../types";

/** 一个复盘工作区一份。异步回调核对同一加载、订阅和作业，不持有页面节点。 */
export class ReviewFlow {
  detail: RecordDetail | null = null;
  curIdx = 0;
  analysis: ReviewAnalysis | null = null;
  liveOwnership: number[] | null = null;
  hintData: PositionHints | null = null;
  postMove: ReviewQuickHint | "failed" | null = null;
  quickStale = false;
  activeHint: { source: RecordDetail; moves: number; controller: AbortController } | null = null;
  loadRequest = 0;
  reads = new AbortController();
  loading = false;
  takeoverPending = false;
  hintStatus: "loading" | "error" | null = null;
  reviewRunning = false;
  queueState: ReviewSnapshot["status"] = "done";
  eta: number | null = null;
  controlSerial = 0;
  pendingControl: { request: number; action: string; force: boolean; serial: number } | null = null;
  activeJob: ReviewSnapshot | null = null;
  syncSerial = 0;
  reviewProgress: { done: number; total: number; visits: number } | null = null;
  reviewFailed = false;
  publishedJob?: string;
  publishing = 0;
  publishFailed = false;

  invalidateEngine() {
    this.activeHint?.controller.abort();
    this.activeHint = null;
    this.hintData = null;
    this.hintStatus = null;
    this.postMove = null;
    this.liveOwnership = null;
  }
}
