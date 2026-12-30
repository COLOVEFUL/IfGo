import { api } from "../../api";
import type { components } from "../../generated/api";
import type { StrengthSnapshot } from "../../types";
import { validBand } from "../review/rank";
import { distribution, type Row } from "../review/recent";
import { matchesReport } from "../review/useStrength";

export type Method = "calibrated" | "quick";
export type Reading = { center:number; model:string; moves:number };
export type Evidence = {row:Row; quick?:Reading; calibrated?:Reading; failed?:boolean};
type Quick = components["schemas"]["FoxReference"];

// 两种结果各自核对原谱。以最后一次整谱来源核对为准，失效时不把快速值算入旧分组。
async function readOne(row:Row, signal:AbortSignal):Promise<Evidence> {
  const {record,side} = row;
  const {file,record_version,analysis_revision} = record;
  if (!analysis_revision || record.size!==19 || (record.player_color && record.player_color!==side))
    return {row};
  const query = new URLSearchParams({file,record_version});
  const evidence:Evidence = {row};
  try {
    const quick = await api<Quick>("/api/review/quick-strength?"+query,undefined,signal);
    const player = quick.sides.find(s=>s.color===side);
    if (quick.record_version===record_version && player?.status==="ok" && validBand(player.rating))
      evidence.quick={center:player.rating.center,model:"fox-v03",moves:player.moves};
  } catch {
    if (signal.aborted) throw signal.reason;
    evidence.failed=true;
  }
  query.set("analysis_revision",analysis_revision);
  try {
    const result = await api<StrengthSnapshot>("/api/review/strength?"+query,undefined,signal);
    if (!matchesReport(result,record)) return {row,failed:true};
    const s=result.sides[side-1];
    if (s.status==="estimated" && validBand(s.rating) && result.model_key)
      evidence.calibrated={center:s.rating.center,model:result.model_key,moves:s.sampled};
  } catch {
    if (signal.aborted) throw signal.reason;
    return {row,failed:true};
  }
  return evidence;
}

export async function loadEvidence(rows:Row[], signal:AbortSignal) {
  const list:Evidence[]=[];
  // 只读最新十五局。不发启动命令，控制同时读谱和核对模型的次数。
  for (let i=0;i<Math.min(rows.length,15);i+=2) {
    signal.throwIfAborted();
    const pair = rows.slice(i,Math.min(15,i+2));
    list.push(...await Promise.all(pair.map(row=>readOne(row,signal))));
  }
  return list;
}

export function summary(list:Evidence[], method:Method) {
  // 窗口先按原谱日期截取。不能用更早的有效读数跨过缺局，也不能跨版本补齐。
  const window=(start:number,count:number)=>{
    const sample=list.slice(start,start+count);
    const values:Reading[]=[];
    for (const item of sample) {
      const r=item[method];
      if (r && r.model && Number.isFinite(r.center) && r.center>=0 && r.center<=13) values.push(r);
    }
    const mixed=new Set(values.map(v=>v.model)).size>1;
    const stats=values.length===count && !mixed ? distribution(values.map(v=>v.center)) : null;
    return {count,available:values.length,stats,mixed};
  };
  const five=window(0,5), fifteen=window(0,15), ten=window(0,10), prior=window(5,5);
  const tied=!!ten.stats && list[4].row.record.date===list[5].row.record.date;
  const change=(!tied && ten.stats && prior.stats && five.stats)
    ? five.stats.median-prior.stats.median : null;
  return {five,fifteen,change,tied,ten,previous:prior.stats?.median};
}
