import { bySeverity, ratedMoves, type KeyMove } from "../../key-moves";
import type { RecordDetail } from "../../types";

export const span = 60;
export type Color = 1 | 2;
export interface Performance {
  side: Color;
  total: number;
  rated: number;
  hits: number;
  rate: number | null;
  average: number | null;
  moves: KeyMove[];
  quality?: ReturnType<typeof quality>;
  questions: KeyMove[];
  first?: KeyMove;
}
export interface Segment {
  start: number;
  end: number;
  sides: [Performance, Performance];
}

function empty(side: Color): Performance {
  return { side, total: 0, rated: 0, hits: 0, rate: null, average: null, moves: [], questions: [] };
}
function segment(start: number, end: number): Segment {
  return { start, end, sides: [empty(1), empty(2)] };
}
export function verified(record: RecordDetail) {
  const a = record.analysis;
  return !!(a?.fingerprint?.trim() && a.positions.length === record.moves.length + 1 &&
    a.file === record.file && a.record_version === record.record_version &&
    a.model?.trim() && a.backend?.trim() && a.visits && a.pick_version === 2 && a.perspective === "black");
}

function include(row: Performance, move: KeyMove) {
  row.rated++;
  row.moves.push(move);
  if (move.result.grade === "preferred") row.hits++;
  row.average = (row.average ?? 0) + move.result.pointLoss;
  if (move.result.grade === "bad" || move.result.grade === "doubtful") {
    row.questions.push(move);
    if (!row.first || bySeverity(move, row.first) < 0) row.first = move;
  }
}

export function near(move: KeyMove) {
  return move.result.grade === "preferred" || move.result.grade === "good";
}
export function critical(move: KeyMove) {
  const p = move.before.winrate_black;
  return p >= 0.2 && p <= 0.8;
}

function quality(moves: KeyMove[]) {
  // 同一格中不能只给部分手叠加先验，旧谱或任一缺值时统一按局势修正。
  const prior = moves.every(({before}) => before.best_prior != null &&
    before.best_prior > 0 && before.best_prior <= 1);
  const key = moves.filter(critical);
  let win = 0, points = 0, adjustedWin = 0, total = 0;
  for (const {before, result} of moves) {
    const p = before.winrate_black;
    const weight = Math.max(.15, 4*p*(1-p)) * (prior ? (1+before.best_prior!)/2 : 1);
    total += weight;
    win += result.winLoss;
    points += weight * Math.min(5, result.pointLoss);
    adjustedWin += weight * Math.min(15, result.winLoss);
  }
  return {
    near:moves.filter(near).length, severe:moves.filter(m=>m.result.grade==="bad").length,
    win:win/moves.length, critical:key.length, handled:key.filter(near).length,
    points:points/total, adjustedWin:adjustedWin/total, prior,
  };
}

// 手数和阶段都使用原手号，不因停着和缺值而移动边界。
export function performanceReport(record: RecordDetail, phases=false): Segment[] {
  if (!verified(record)) return [];
  const length = record.moves.length;
  const all = segment(1, length);
  const list = [all];
  if (record.size === 19 && length > span) {
    if (phases) {
      list.push(segment(1,60),segment(61,Math.min(150,length)));
      if (length>150) list.push(segment(151,length));
    } else {
      for (let i=0; i<length; i+=span) list.push(segment(i+1,Math.min(i+span,length)));
    }
  }
  function part(n:number) {
    if (phases) return list[n<=60 ? 1 : n<=150 ? 2 : 3];
    return list[1+Math.floor((n-1)/span)];
  }
  for (const [i, move] of record.moves.entries()) {
    all.sides[move.color - 1].total++;
    if (list.length > 1) part(i+1).sides[move.color - 1].total++;
  }
  for (const move of ratedMoves(record, record.analysis, 0)) {
    if (move.point === null) continue;
    include(all.sides[move.color - 1], move);
    if (list.length > 1) include(part(move.n).sides[move.color - 1], move);
  }
  for (const section of list) for (const row of section.sides) {
    if (!row.rated) continue;
    row.rate = 100 * row.hits / row.rated;
    row.average = row.average! / row.rated;
    row.quality = quality(row.moves);
  }
  return list;
}

export function performanceFor(record: RecordDetail, side: Color) {
  return performanceReport(record)[0]?.sides[side - 1] ?? null;
}

export function initialSide(record: RecordDetail, filter: number, all?: Segment): Color {
  if (record.player_color) return record.player_color;
  if (filter === 1 || filter === 2) return filter;
  return !all?.sides[0].first && all?.sides[1].first ? 2 : 1;
}

// 仅比较相邻且样本充足的两段，先比较未舍入的比例和均损，再格式化文字。
export function comparison(parts: Segment[], side: Color) {
  for (let i = parts.length - 1; i >= 2; i--) {
    const from = parts[i - 1].sides[side - 1], to = parts[i].sides[side - 1];
    if (from.rated >= 20 && to.rated >= 20 && from.hits * to.rated === to.hits * from.rated &&
        from.average !== null && to.average !== null && Math.abs(to.average - from.average) >= 1)
      return { index: i, rate: from.rate!, from: from.average, to: to.average };
  }
}
