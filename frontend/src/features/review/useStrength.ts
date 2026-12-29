import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { api, ApiError, command, onWs, stateSynchronized } from "../../api";
import { errText, t } from "../../i18n";
import type { RecordDetail, ReviewSnapshot, StrengthSnapshot, WsEvent } from "../../types";
import { verified } from "./performance";

export interface ReportContext {
  record: RecordDetail;
  state: ReviewSnapshot["status"];
  progress: { done: number; total: number; visits: number } | null;
  job?: string;
  filter: number;
}
export type Scope = NonNullable<StrengthSnapshot["scope"]>;
type Progress = Extract<WsEvent, {type:"strength_progress"}>;
export const profiles = ["20k","15k","10k","5k","1k","1d","2d","3d","4d","5d","6d","7d","8d","9d"];
export const planned = (side:StrengthSnapshot["sides"][number]) => Math.min(32,side.eligible ?? 0);
const active = (s?:StrengthSnapshot) => s?.state === "queued" || s?.state === "running";

export function profileRange(ranks: readonly string[]): [number, number] | undefined {
  if (ranks.length !== 1 && ranks.length !== 2) return;
  const low = profiles.indexOf(ranks[0]);
  if (low < 0) return;
  if (ranks.length === 1) return [low, low];
  const high = profiles.indexOf(ranks[1]);
  if (high <= low || (low === 0 && high === profiles.length - 1)) return;
  return [low, high];
}

function matchesSource(data: Progress | StrengthSnapshot, record: RecordDetail) {
  return data.scale === "human-profile-v4" && data.file === record.file &&
    data.record_version === record.record_version && !!record.analysis_revision &&
    data.analysis_revision === record.analysis_revision;
}

export function matchesReport(data: StrengthSnapshot, record: RecordDetail): boolean {
  const targets = data.scope === "both" ? 2 : data.scope ? 1 : 0;
  const expected=data.sides.reduce((sum,s)=>sum+(
    data.scope==="both" || data.scope===(s.color===1?"black":"white") ? planned(s)*profiles.length : 0),0);
  if (!matchesSource(data,record) || data.sides.length !== 2 || data.completed > data.total ||
      data.total !== expected || (data.state === "done" && data.completed !== data.total) ||
      (data.state === "blocked") !== !targets || !!targets !== !!data.basis ||
      !!data.job_id !== !["idle","blocked"].includes(data.state)) return false;
  for (const [i, s] of data.sides.entries()) {
    const targeted = data.scope === "both" || data.scope === (i ? "white" : "black");
    const finished = s.status === "estimated" || s.status === "indistinct";
    if (s.color !== i + 1 || s.sampled > planned(s) || (!!s.extra && (s.eligible!==16 || s.extra>4)) || (s.status !== "estimated" && s.ranks.length)) return false;
    if (targeted && (data.state === "done" ? !finished :
        active(data) ? s.status !== "pending" : s.status !== "ready")) return false;
    if (s.status === "pending" && !targeted) return false;
    if (s.status === "too_short" && planned(s)>=16) return false;
    if (finished) {
      if (!data.job_id || s.sampled !== planned(s) || planned(s)<16) return false;
      if (s.status === "estimated" && !profileRange(s.ranks)) return false;
    } else if (s.status !== "pending" && s.sampled !== 0) return false;
    if ((s.status === "ready" || s.status === "pending") && planned(s)<16) return false;
  }
  return true;
}

// 进度帧没有档位。跨任务和终态只触发复核，不能直接拼接结果。
export function mergeProgress(prior: StrengthSnapshot | undefined, ev: Progress, record: RecordDetail) {
  if (!matchesSource(ev,record)) return "ignore";
  if (!prior || prior.job_id !== ev.job_id || prior.basis !== ev.basis ||
      prior.scope !== ev.scope || prior.total !== ev.total) return "refresh";
  if (ev.seq <= prior.seq) return "ignore";
  if (!active(prior) || ev.state !== "running" || ev.seq !== prior.seq + 1 ||
      ev.completed < prior.completed || ev.completed > ev.total) return "refresh";
  return {...prior, state:ev.state, seq:ev.seq, completed:ev.completed, eta:ev.eta,
    sides:prior.sides.map(s => {
      if (s.status !== "pending") return s;
      const moves = Math.floor(ev.completed / profiles.length);
      const other = prior.sides[2-s.color];
      const sampled = ev.scope === "both" ? Math.min(planned(s),
        Math.max(moves-planned(other),Math.floor((moves+2-s.color)/2))) : moves;
      return {...s,sampled};
    })};
}

export function useStrength(source: () => ReportContext | null, open: () => boolean) {
  const snapshot = shallowRef<StrengthSnapshot>();
  const fault = ref("");
  const stale = ref(false);
  const saving = ref(false);
  const checking = ref(false);
  const busy = computed(() => active(snapshot.value));
  const ready = computed(() => {
    const ctx = source();
    return !!ctx?.record.analysis_revision && ctx.state === "done" && verified(ctx.record) &&
      stateSynchronized.value && !stale.value;
  });
  const lifetime = new AbortController();
  let read: AbortController | undefined;
  let epoch = 0;
  let mounted = false;
  let again = false;
  let boundRevision: string | undefined;
  const available = () => mounted && ready.value && !document.hidden;
  const identity = () => {
    const record = source()!.record;
    return {file: record.file, record_version: record.record_version,
      analysis_revision: record.analysis_revision!};
  };

  function reset() {
    epoch++;
    read?.abort();
    read = undefined;
    snapshot.value = undefined;
    fault.value = "";
    saving.value = checking.value = again = false;
  }
  function failed(error: unknown) {
    if (error instanceof ApiError && ["strength.stale","record.stale","record.not_found",
        "record.invalid_sgf","record.unsupported_sgf"].includes(error.code)) {
      stale.value = true;
      snapshot.value = undefined;
    }
    fault.value = errText(error);
  }
  function accept(data: StrengthSnapshot) {
    const record = source()?.record;
    if (!record || !matchesReport(data,record)) throw new ApiError("review.invalid_result",{});
    const prior = snapshot.value;
    if (prior?.job_id && data.job_id === prior.job_id &&
        (data.basis !== prior.basis || data.scope !== prior.scope ||
         data.seq < prior.seq || data.completed < prior.completed)) throw new ApiError("strength.stale",{});
    boundRevision = data.analysis_revision;
    snapshot.value = data;
    fault.value = "";
  }

  // 读写过程中收到终态或跨页通知，合并为一次后续只读检查。
  function reconcile() {
    if (!available()) return;
    if (saving.value || read) again = true;
    else void refresh();
  }
  async function refresh(verify = false): Promise<boolean> {
    if (!available() || saving.value || (read && !verify)) return false;
    read?.abort();
    const controller = read = new AbortController();
    const request = ++epoch;
    checking.value = verify;
    again = false;
    try {
      const query = new URLSearchParams(identity());
      const data = await api<StrengthSnapshot>(`/api/review/strength?${query}`, undefined,
        AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]));
      if (request !== epoch || !available()) return false;
      accept(data);
      return true;
    } catch (e) {
      if (request === epoch && mounted) {
        snapshot.value = undefined;
        failed(e);
      }
      return false;
    } finally {
      if (request === epoch) {
        read = undefined;
        checking.value = false;
        if (again) reconcile();
      }
    }
  }

  async function control(scope: Scope, cancelJob?: string) {
    const previous = snapshot.value;
    if (!available() || checking.value || saving.value || !previous?.basis) return;
    if (cancelJob ? !active(previous) || cancelJob !== previous.job_id || scope !== previous.scope
                  : active(previous)) return;
    read?.abort();
    read = undefined;
    saving.value = true;
    again = false;
    const request = ++epoch;
    try {
      const data = await command("/api/review/strength", {
        ...identity(), basis:previous.basis, scope, action:cancelJob ? "cancel":"start",
        ...(cancelJob ? {job_id:cancelJob} : {}),
      },AbortSignal.any([lifetime.signal,AbortSignal.timeout(15000)]));
      if (request !== epoch || !mounted) return;
      if (data.basis !== previous.basis || (cancelJob && data.job_id !== cancelJob))
        throw new ApiError("strength.stale",{});
      accept(data);
    } catch (e) {
      if (request === epoch && mounted) failed(e);
    } finally {
      if (request === epoch) {
        saving.value = false;
        if (again) reconcile();
      }
    }
  }

  function sync() {
    reset();
    const record = source()?.record;
    if (!open() || !record) boundRevision = undefined;
    stale.value = !!(boundRevision && source()?.state === "done" &&
      record?.analysis_revision !== boundRevision);
    if (available()) void refresh();
  }
  // 推荐流每帧都会刷新上下文，只比较真正影响报告的来源字段。
  watch([
    () => source()?.record.file,
    () => source()?.record.record_version,
    () => source()?.record.analysis_revision,
    () => source()?.state,
    () => source()?.job,
    () => stateSynchronized.value,
  ], sync);
  watch(open, value => {
    if (value && !read && !saving.value) {
      snapshot.value = undefined;
      reconcile();
    }
  });
  const off = onWs(ev => {
    if (ev.type === "engine_restarted" || ev.type === "engine") return sync();
    const record = source()?.record;
    if (ev.type !== "strength_progress" || !record || !available() || !matchesSource(ev,record)) return;
    if (read || saving.value) {
      if (ev.state !== "queued" || !saving.value) again = true;
      return;
    }
    const result = mergeProgress(snapshot.value, ev, record);
    if (result === "refresh") reconcile();
    else if (result !== "ignore") snapshot.value = result;
  });
  onMounted(()=>{
    mounted = true;
    const options = {signal:lifetime.signal};
    document.addEventListener("visibilitychange", sync, options);
    window.addEventListener("focus", () => {
      if (!saving.value && !read && (open() || busy.value)) void refresh();
    }, options);
    window.addEventListener("ifgo-instance", sync, options);
    sync();
  });
  onBeforeUnmount(()=>{
    mounted = false;
    off();
    lifetime.abort();
    reset();
  });

  const wait = computed(() => {
    const ctx = source();
    if (!ctx) return "";
    const {state,progress} = ctx;
    if (stale.value) return t("strength.stale");
    if (state === "error") return t("strength.failed");
    if (state === "paused") return t("strength.paused");
    if (state !== "done") return t("strength.wait") +
      (progress ? " " + progress.done + " / " + progress.total : "");
    return verified(ctx.record) ? "" : t("strength.rebuild");
  });
  const badge = computed(() => {
    const s = snapshot.value;
    if (!stateSynchronized.value && source()?.record.analysis_revision) return t("strength.checking");
    if (!ready.value || !s || fault.value) return "";
    if (busy.value) return Math.min(99, Math.floor(s.completed * 100 / s.total))+"%";
    if (s.state === "done") return t("strength.doneShort");
    return "";
  });
  return {snapshot, fault, saving, checking, busy, ready, refresh, control, wait, stale, badge};
}
export type StrengthTracker = ReturnType<typeof useStrength>;
