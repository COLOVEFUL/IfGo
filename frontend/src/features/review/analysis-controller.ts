import type { ReviewEvent, ReviewSnapshot, ReviewControlReply, BodyOf, RecordDetail } from "../../types";
import type { ReviewFlow } from "./flow";
import { mergeReview, publishedAnalysis } from "./state";

export function createAnalysisController(flow: ReviewFlow, ports: {
  visible: () => boolean;
  api: typeof import("../../api").api;
  errText: typeof import("../../i18n").errText;
  toast: typeof import("../../ui/dialog").toast;
  updateButtons: () => void;
  command: typeof import("../../api").command;
  t: typeof import("../../i18n").t;
  errPayloadText: typeof import("../../i18n").errPayloadText;
  render: () => void;
}) {
  const { visible, api, errText, toast, updateButtons, command, t, errPayloadText, render } = ports;

  /** 控制请求在途时可以暂显等待。最终状态只由已接纳的作业投影。 */
  function projectJob(job: ReviewSnapshot): void {
    flow.queueState = job.status;
    flow.eta = job.eta ?? null;
    flow.reviewFailed = flow.queueState === "error";
    flow.reviewRunning = !flow.reviewFailed && flow.queueState !== "done";
    flow.reviewProgress =
      flow.reviewRunning && job.progress
        ? {
            done: job.progress,
            total: job.total,
            visits: job.visits ?? flow.analysis?.visits ?? 0,
          }
        : null;
  }

  function acceptSnapshot(job: ReviewSnapshot, event?: ReviewEvent): void {
    if (!flow.detail || flow.loading) return;
    const merged = mergeReview(flow.detail, { job: flow.activeJob, analysis: flow.analysis }, job, event);
    if (merged === "ignore") {
      // 同序号只读确认不重复追加或重发终态。允许恢复被临时操作遮盖的按钮。
      if (
        !event &&
        job &&
        flow.activeJob &&
        job.file === flow.detail.file &&
        job.record_version === flow.detail.record_version &&
        job.job_id === flow.activeJob.job_id &&
        job.seq === flow.activeJob.seq &&
        job.status === flow.activeJob.status
      ) {
        projectJob(flow.activeJob);
        updateButtons();
      }
      return;
    }
    if (merged === "snapshot") {
      if (event) void syncReview();
      return;
    }
    const changed = flow.activeJob?.job_id !== job.job_id || flow.activeJob?.seq !== job.seq;
    flow.activeJob = job;
    flow.analysis = merged.accepted.analysis;
    projectJob(job);
    if (changed && flow.queueState === "done") {
      toast(t("rv.done"));
      void reloadAnalysis();
    } else if (changed && flow.reviewFailed && job.error) {
      toast(t("rv.failed", { msg: errPayloadText(job.error) }), true);
    }
    render();
  }

  /** 同谱的分析重读不改变来源，用户重新打开同一份文件则属于新的加载。 */
  function reviewSource(): () => boolean {
    const request = flow.loadRequest;
    const file = flow.detail?.file;
    const version = flow.detail?.record_version;
    return () =>
      !flow.loading && request === flow.loadRequest && flow.detail?.file === file && flow.detail?.record_version === version;
  }

  async function syncReview(recovering = false): Promise<void> {
    if (!visible() || !flow.detail?.record_version || flow.loading) return;
    const source = reviewSource();
    const serial = ++flow.syncSerial;
    const before = flow.activeJob;
    const control = flow.controlSerial;
    const query = new URLSearchParams({ file: flow.detail.file, record_version: flow.detail.record_version });
    try {
      const reply = await api<ReviewControlReply>(`/api/review/snapshot?${query}`, undefined, flow.reads.signal);
      if (serial !== flow.syncSerial || control !== flow.controlSerial || !source()) return;
      if (before !== flow.activeJob && (reply.kind !== "job" || flow.activeJob?.job_id !== reply.job.job_id)) {
        void syncReview();
        return;
      }
      if (reply.kind === "job") acceptSnapshot(reply.job);
      else {
        flow.activeJob = null;
        flow.analysis = flow.detail ? publishedAnalysis(flow.detail) : null;
        flow.reviewRunning = false;
        flow.reviewFailed = false;
        flow.reviewProgress = null;
        flow.queueState = "done";
        render();
        void reloadAnalysis();
      }
    } catch (e) {
      if (serial === flow.syncSerial && control === flow.controlSerial && source() && before === flow.activeJob) {
        // 首次分析命令可能在读取其他谱时结束。确认失败时保留已接纳的结果和重试入口。
        if (recovering && flow.reviewRunning && !flow.pendingControl) {
          flow.reviewRunning = false;
          flow.reviewFailed = true;
          flow.queueState = "error";
          updateButtons();
        }
        toast(errText(e), true);
      }
    }
  }

  /** 自动进入只校验/升级缓存；显式点击可重新计算，同谱任务由后端去重。 */
  async function startAnalysis(
    force = false,
    action: BodyOf<"/api/review/analyze">["action"] = "auto",
  ): Promise<void> {
    if (
      !visible() ||
      !flow.detail ||
      flow.loading ||
      (flow.reviewRunning && action === "auto" && (!force || flow.queueState !== "paused"))
    )
      return;
    const file = flow.detail.file;
    const request = flow.loadRequest;
    if (
      flow.pendingControl?.request === request &&
      flow.pendingControl.action === action &&
      flow.pendingControl.force === force
    )
      return;
    const serial = ++flow.controlSerial;
    flow.pendingControl = { request, action, force, serial };
    const prior = flow.activeJob;
    if (!flow.reviewRunning || force) {
      flow.queueState = "running";
      flow.eta = null;
      flow.reviewProgress = null;
    }
    flow.reviewRunning = true;
    flow.reviewFailed = false;
    updateButtons();
    try {
      const result = await command("/api/review/analyze", {
        file,
        force,
        action,
        record_version: flow.detail.record_version,
      });
      if (request !== flow.loadRequest || flow.detail?.file !== file || serial !== flow.controlSerial) return;
      if (flow.activeJob !== prior && (result.kind === "idle" || flow.activeJob?.job_id !== result.job.job_id)) {
        void syncReview();
      } else if (result.kind === "job") {
        acceptSnapshot(result.job);
      } else {
        flow.activeJob = null;
        flow.analysis = publishedAnalysis(flow.detail);
        flow.reviewProgress = null;
        flow.queueState = result.status;
        flow.reviewRunning = result.status === "paused";
        render();
      }
    } catch (e) {
      if (request !== flow.loadRequest || flow.detail?.file !== file || serial !== flow.controlSerial) return;
      // 另一页可能已暂停、重算或结束。旧命令失败不代表当前分析任务失败。
      if (flow.activeJob !== prior) {
        void syncReview();
        return;
      }
      if (flow.activeJob) {
        projectJob(flow.activeJob);
        void syncReview();
      } else {
        flow.reviewRunning = false;
        flow.reviewFailed = true;
      }
      updateButtons();
      toast(errText(e), true);
    } finally {
      if (flow.pendingControl?.serial === serial) flow.pendingControl = null;
    }
  }

  let publication = 0;
  async function reloadAnalysis(): Promise<"replaced" | "updated" | undefined> {
    if (!visible() || !flow.detail) return;
    const current = flow.detail;
    const source = reviewSource();
    const expected = flow.activeJob;
    const control = flow.controlSerial;
    const serial = ++publication;
    flow.publishing = serial;
    flow.publishFailed = false;
    updateButtons();
    try {
      const loaded = await api<RecordDetail>(
        `/api/records/${encodeURIComponent(current.file)}`,
        undefined,
        flow.reads.signal,
      );
      if (serial !== flow.publishing || !source() || expected !== flow.activeJob || control !== flow.controlSerial) return;
      if (loaded.file !== current.file || loaded.record_version !== current.record_version) {
        flow.publishFailed = true;
        toast(t("err.record_stale"), true);
        return "replaced";
      }
      // 只替换分析，保留盘面投影与正在核对的最新作业。
      flow.analysis = publishedAnalysis({ ...current, analysis: loaded.analysis });
      current.analysis = flow.analysis;
      current.analysis_revision = loaded.analysis_revision;
      flow.publishedJob = expected?.status === "done" ? expected.job_id : undefined;
      render();
      return "updated";
    } catch (e) {
      if (flow.publishing === serial && source() && expected === flow.activeJob && control === flow.controlSerial) {
        flow.publishFailed = true;
        toast(errText(e), true);
      }
    } finally {
      if (flow.publishing === serial) {
        flow.publishing = 0;
        if (visible()) updateButtons();
      }
    }
  }
  return { acceptSnapshot, projectJob, startAnalysis, syncReview, reloadAnalysis };
}
