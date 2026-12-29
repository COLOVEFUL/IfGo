import type { RecordDetail, ReviewSnapshot } from "../../types";
import type { ReviewFlow } from "./flow";
import { publishedAnalysis } from "./state";

export function createRecordLoader(flow: ReviewFlow, ports: {
  visible: () => boolean;
  api: typeof import("../../api").api;
  errText: typeof import("../../i18n").errText;
  toast: typeof import("../../ui/dialog").toast;
  updateButtons: () => void;
  ApiError: typeof import("../../api").ApiError;
  beforeLoad: () => void;
  clearPanel: () => void;
  clearBoard: () => void;
  cancelSubscription: () => void;
  loadedEvent: () => void;
  forget: () => void;
  leave: () => void;
  reapplyReview: () => void;
  restoreView: () => void;
  startAnalysis: () => void;
  projectJob: (job:ReviewSnapshot) => void;
  currentReview: () => {file:string} | null;
  missingFiles: Set<string>;
}) {
  const { visible, api, errText, toast, updateButtons, ApiError, beforeLoad, clearPanel, clearBoard, cancelSubscription, loadedEvent, forget, leave, reapplyReview, startAnalysis, projectJob, currentReview, missingFiles } = ports;

  /** 只撤销页面读取及回复所有权。已提交的后台分析由服务端独立维护。 */
  function invalidateReads(): number {
    ++flow.loadRequest;
    ++flow.syncSerial;
    ++flow.controlSerial;
    flow.publishing = 0;
    flow.publishFailed = false;
    flow.publishedJob = undefined;
    flow.pendingControl = null;
    flow.reads.abort();
    flow.reads = new AbortController();
    return flow.loadRequest;
  }

  async function load(file: string, moves = 0, version?: string, check?: (detail: RecordDetail) => boolean): Promise<void> {
    beforeLoad();
    const request = invalidateReads();
    flow.loading = true;
    flow.quickStale = false;
    clearPanel();
    cancelSubscription();
    flow.hintData = null;
    flow.postMove = null;
    flow.hintStatus = null;
    clearBoard();
    updateButtons();
    try {
      const loaded = await api<RecordDetail>(
        `/api/records/${encodeURIComponent(file)}`,
        undefined,
        flow.reads.signal,
      );
      if (request !== flow.loadRequest || !visible()) return;
      missingFiles.delete(file);
      if (loaded.file !== file.replace(/\\/g, "/")) throw new ApiError("record.stale", {});
      if (check && !check(loaded)) throw new ApiError("record.stale", {});
      // 在此之前保持上次已接纳的棋谱、手数和分析状态，离屏或失败不能切换来源。
      flow.queueState = "done";
      flow.eta = null;
      flow.activeJob = null;
      flow.reviewRunning = false;
      flow.reviewProgress = null;
      flow.reviewFailed = false;
      flow.analysis = publishedAnalysis(loaded);
      flow.detail = { ...loaded, analysis: flow.analysis };
      flow.liveOwnership = null;
      flow.curIdx = version !== undefined && (!version || version !== loaded.record_version) ? 0 : moves;
      flow.loading = false;
      reapplyReview();
      loadedEvent();
      void startAnalysis();
    } catch (e) {
      if (request !== flow.loadRequest || !visible()) return;
      toast(errText(e), true);
      if (e instanceof ApiError && ["record.not_found", "record.invalid_sgf"].includes(e.code)) {
        missingFiles.add(file);
        if (currentReview()?.file === file) {
          flow.detail = null;
          forget();
          flow.analysis = null;
          flow.curIdx = 0;
        }
        if (visible()) leave();
      }
    } finally {
      if (request === flow.loadRequest) {
        const restore = flow.loading && flow.detail && visible();
        if (restore && flow.activeJob) projectJob(flow.activeJob);
        flow.loading = false;
        if (restore) ports.restoreView();
        updateButtons();
      }
    }
  }
  return { invalidateReads, load };
}
