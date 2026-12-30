import { ratedMoves, bySeverity, problems } from "../../key-moves";
import type { RecordDetail } from "../../types";
import { verified, type Color } from "./performance";

export type Opponent = "" | "human" | "ai";
export type Mode = "ordinary" | "teaching" | "assisted";
export interface Selection {
  file: string;
  version: string;
  side?: Color;
  opponent: Opponent;
  mode: Mode;
  modeChecked?: boolean;
  rank: string;
  record?: RecordDetail;
  updating?: boolean;
}

function validDate(date: string) {
  const ms = Date.parse(date + "T00:00:00Z");
  return /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(ms) &&
    new Date(ms).toISOString().slice(0, 10) === date;
}

function stats(record: RecordDetail, side: Color) {
  const moves = ratedMoves(record, record.analysis, side).filter(m => m.point != null);
  if (!moves.length) return;
  // 评级已经精确到 1e-8 目。先累加整数，避免浮点累积把相同均损排出胜负。
  const avg = (list:typeof moves)=>list.reduce((sum,m)=>sum+Math.round(m.result.pointLoss*1e8),0)/list.length/1e8;
  const start = moves.filter(m => m.n <= 60);
  const end = moves.filter(m => m.n > record.moves.length - 60);
  const windows = record.moves.length >= 120 && start.length >= 20 && end.length >= 20
    ? [avg(start), avg(end)] : null;
  const first = problems(moves).sort(bySeverity)[0];
  return { rated: moves.length, loss: avg(moves), windows, target: first?.n };
}

export function distribution(values: number[]) {
  const sorted = [...values].sort((a,b) => a - b);
  const quantile = (p: number) => {
    const index = (sorted.length - 1) * p;
    const low = sorted[Math.floor(index)], high = sorted[Math.ceil(index)];
    return low + (index % 1) * (high - low);
  };
  return sorted.length >= 5 ? { median: quantile(.5), low: quantile(.25), high: quantile(.75) } : null;
}

export type Row = NonNullable<ReturnType<typeof stats>> & { record: RecordDetail; side: Color; opponent: Opponent; mode: Mode; rank: string };
type Reason = "updating" | "unverified" | "unknown" | "date" | "duplicate" | "sample" | "older" | "unavailable" | "unconfirmed";

export function compareRecent(choices: Selection[], limit=10) {
  const excluded: { file: string; reason: Reason }[] = [];
  const seen = new Set<string>();
  const groups = new Map<string, Row[]>();
  for (const { file, version, side, opponent, mode, rank, updating, record: r } of choices) {
    const reject = (reason: Reason) => excluded.push({ file, reason });
    if (updating) { reject("updating"); continue; }
    if (!r || file !== r.file || version !== r.record_version) { reject("unavailable"); continue; }
    if (!side || !opponent || (opponent === "ai" && !rank.trim())) { reject("unconfirmed"); continue; }
    if (!r.analysis_revision || !verified(r) ||
        (r.analysis?.visits ?? 0) < (r.analysis?.backend === "eigen" ? 160 : 800)) { reject("unverified"); continue; }
    if (!validDate(r.date)) { reject("date"); continue; }
    const c = r.conditions;
    if (!c?.stated_komi || !c.rule || (!c.main && !c.overtime)) { reject("unknown"); continue; }
    const values = stats(r, side);
    if (!values) { reject("sample"); continue; }
    // 去掉文件名、棋手和注释。执色、时间以及分析变化均不能把同一条实战变成两局。
    const opening = [r.size, r.komi, c.handicap, r.initial_player,
      [...r.initial_stones].map(s => [s.point, s.color]).sort((a,b) => a[0] - b[0])];
    const id = JSON.stringify([opening, r.moves.map(m => [m.color, m.point])]);
    if (seen.has(id)) { reject("duplicate"); continue; }
    seen.add(id);
    const a = r.analysis!;
    const group = JSON.stringify([opening, c.origin ?? "", c.rule, c.main, c.overtime, opponent, mode,
      opponent === "ai" ? rank.trim() : "", a.fingerprint, a.backend, a.model, a.visits]);
    const rows = groups.get(group) ?? [];
    rows.push({ record: r, side, opponent, mode, rank, ...values });
    groups.set(group, rows);
  }
  const sets = Array.from(groups.values(), list => {
    list.sort((a,b) => b.record.date.localeCompare(a.record.date) || a.record.file.localeCompare(b.record.file));
    for (const row of list.slice(limit)) excluded.push({ file: row.record.file, reason: "older" });
    const rows = list.slice(0, limit);
    const values = rows.map(r => r.loss);
    return { rows, summary: distribution(values),
      older: distribution(values.slice(5,10)), newer: distribution(values.slice(0, 5)) };
  });
  return { sets, excluded };
}
