import { api, ApiError, command } from "../../api";
import type { components } from "../../generated/api";
import type { RecordDetail, ReviewControlReply } from "../../types";
import { compareRecent, type Selection, type Row } from "../review/recent";

export type Book=components["schemas"]["GrowthBook"];
export type Entry=Book["entries"][number];
export function entry(row:Row): Entry {
  const {file,record_version:version,analysis_revision:analysis}=row.record;
  return {file,version,analysis:analysis!,side:row.side,mode:row.mode,opponent:row.opponent==="ai"?"ai":"human",
    rank:row.opponent==="ai"?row.rank.trim():""};
}
export const readBook=(signal:AbortSignal)=>api<Book>("/api/growth",undefined,signal);
export const changeBook=(revision:string,action:"add"|"remove"|"clear",entries:Entry[],signal:AbortSignal)=>
  command("/api/growth",{revision,action,entries},signal);

export async function readRecord(item:Entry,signal:AbortSignal):Promise<RecordDetail> {
  const record=await api<RecordDetail>("/api/records/"+encodeURIComponent(item.file),undefined,signal);
  if(record.file!==item.file || record.record_version!==item.version || record.analysis_revision!==item.analysis)
    throw new ApiError("record.stale",{});
  const status=await api<ReviewControlReply>("/api/review/snapshot?"+
    new URLSearchParams({file:item.file,record_version:item.version}),undefined,signal);
  if (status.kind==="job" && (status.job.record_version!==item.version || !["done","error"].includes(status.job.status)))
    throw new ApiError("strength.stale",{});
  return record;
}

// 分批读取，每局去掉归属数组。持久化只保存已选条件和版本，不复制棋谱。
export async function buildHistory(items:Entry[],signal:AbortSignal,progress:(n:number)=>void){
  const list:Selection[]=[];
  for(let i=0;i<items.length;i+=3){
    const part=await Promise.all(items.slice(i,i+3).map(async item=>{
      try {
        const record=await readRecord(item,signal);
        return {...item,record:{...record,analysis:record.analysis && {...record.analysis,
          positions:record.analysis.positions.map(p=>({...p,ownership:[]}))}}};
      } catch(e){
        if(signal.aborted) throw e;
        return {...item,updating:e instanceof ApiError && e.code==="strength.stale"};
      }
    }));
    list.push(...part);
    progress(list.length);
  }
  return compareRecent(list,Infinity);
}
