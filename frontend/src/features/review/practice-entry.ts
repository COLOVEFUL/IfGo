import type { ReviewFlow } from "./flow";

export interface FirstState {
  file: string;
  side?: number;
  target?: number;
  revision?: string;
  changed?: boolean;
  loading: boolean;
  failed?: boolean;
  checking?: boolean;
  running?: boolean;
  paused?: boolean;
  queued?: boolean;
  empty?: boolean;
  done?: number;
  total?: number;
}

// 自动出题只接受本次作业的前缀或带可核实来源的完整缓存。
export function firstState(flow: ReviewFlow, entry: FirstState, open: (side: number, tentative: boolean) => boolean) {
  const record = flow.detail;
  if (flow.loading || !record || record.file !== entry.file) return entry;
  const side = entry.side ?? record.player_color ?? undefined;
  const total = record.moves.length;
  const data = flow.analysis;
  const count = data?.positions.length ?? 0;
  const job = flow.activeJob;
  const trusted = !!data?.fingerprint?.trim() && data.pick_version === 2 &&
    !!data.model?.trim() && !!data.backend?.trim() && data.file === record.file &&
    data.record_version === record.record_version && !!data.visits &&
    data.visits >= (data.backend === "eigen" ? 160 : 800);
  const published = job?.status === "done" && flow.publishedJob === job.job_id;
  const offline = flow.reviewFailed && !!job?.error?.code.startsWith("engine.") && !job.fingerprint;
  const current = !!job && !!data && job.fingerprint === data.fingerprint &&
    job.backend === data.backend && job.model === data.model && !!job.visits && data.visits! >= job.visits;
  const complete = trusted && !flow.publishing && !flow.publishFailed && count === total + 1 &&
    !!record.analysis_revision && data === record.analysis &&
    ((published && current) || offline);
  const partial = trusted && current && !flow.publishFailed && flow.reviewRunning && job?.progress === count && data !== record.analysis;
  if (entry.target != null) {
    if (entry.changed || entry.revision !== record.analysis_revision || partial ||
        (job?.fingerprint && job.fingerprint !== record.analysis?.fingerprint))
      return { ...entry, changed:true, running:false, failed:false };
    if (side != null && complete)
      return open(side, false) ? null : { ...entry, changed:true, running:false };
  } else if (side != null && (complete || partial) && open(side, !complete)) return null;
  const empty = !total || complete;
  return {
    ...entry, side, loading: false, empty,
    checking: !!flow.publishing, failed: !empty && !flow.publishing && (flow.publishFailed || !flow.reviewRunning),
    running: !empty && flow.reviewRunning, queued: flow.queueState === "queued",
    paused: flow.queueState === "paused", done: Math.max(0, (job?.progress ?? 0) - 1), total,
  };
}
