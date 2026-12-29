import type { Row } from "../review/recent";
import { bySeverity, problems, ratedMoves, type KeyMove } from "../../key-moves";

export type PatternKey="opening"|"middle"|"later"|"closing";
export type Evidence={row:Row; move:KeyMove};
export type Pattern={key:PatternKey; cases:Evidence[]; total:number};
const keys:PatternKey[]=["closing","opening","middle","later"];

// 谱面手数是可重放的分界，仅描述失误分布，不把手号当作棋理原因。
export function diagnose(rows:Row[]):Pattern[]{
  if(rows.length<5) return [];
  const games=rows.map(row=>({row,moves:ratedMoves(row.record,row.record.analysis,row.side)
    .filter(m=>m.point!==null)}));
  return keys.flatMap(key=>{
    const cases:Evidence[]=[];
    let total=0;
    for(const {row,moves} of games){
      const segment=moves.filter(m=>{
        if(key==="closing")return m.n>row.record.moves.length-60;
        if(key==="opening")return m.n<=60;
        return key==="middle"?m.n>60 && m.n<=120:m.n>120;
      });
      if(!segment.length || (key==="closing" && !row.windows))continue;
      total++;
      if(key==="closing" && row.windows && row.windows[1]-row.windows[0]<1-Number.EPSILON*Math.max(1,...row.windows))continue;
      const move=problems(segment).sort(bySeverity)[0];
      if(move) cases.push({row,move});
    }
    return total>=5 && cases.length>=2 ? [{key,cases,total}] : [];
  });
}

// 只评价本人较早的同组实战，每盘等权。同一天的先后次序不可由文件名推断。
export function percentile(rows:Row[], focus:Row){
  const earlier=rows.filter(x=>x.record.file!==focus.record.file && x.record.date<focus.record.date)
    .sort((a,b)=>b.record.date.localeCompare(a.record.date)||a.record.file.localeCompare(b.record.file)).slice(0,20);
  if(earlier.length<5)return;
  const better=earlier.filter(row=>row.loss-focus.loss >
    Number.EPSILON*Math.max(1,Math.abs(row.loss),Math.abs(focus.loss))*2).length;
  return {better,n:earlier.length,percent:Number((100*better/earlier.length).toFixed(1)),earlier};
}
