import type { RecordDetail, VariationMove } from "../../types";
import { replay } from "../../domain/replay";
import { paintFace, paintStone } from "../../board-art";
import { kit } from "../../kit";
import { t } from "../../i18n";
import { pointLabel } from "./feedback";

// 只绘制快照。谱名、棋手和笔记都不进入画布或文件名。
export function drawCard(canvas: HTMLCanvasElement, record:RecordDetail, n:number,
  question:string, line:VariationMove[]) {
  const ctx = canvas.getContext("2d")!;
  const size=record.size, grid=new Int8Array(size*size);
  replay(grid,record,n);
  const labels = new Map<number, number>();
  line.forEach((m,i)=>{
    for (const p of m.captured) { grid[p]=0; labels.delete(p); }
    if (m.point!=null) { grid[m.point]=m.color; labels.set(m.point,i+1); }
  });
  const steps = line.map((m,i)=>String(i+1)+" · "+pointLabel(m.point,size)+
    (m.captured.length ? " ×"+m.captured.length : ""));
  const side=1080, margin=side/(size+1), cell=(side-2*margin)/(size-1);
  canvas.width=1200;
  canvas.height=1400+Math.ceil(steps.length/5)*54;
  ctx.fillStyle="#f7f3e9";
  ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle="#143d32";
  ctx.fillRect(0,0,1200,140);
  const print=(text:string,x:number,y:number,font:number,width:number)=>{
    ctx.font='600 '+font+'px "Segoe UI","Microsoft YaHei",sans-serif';
    ctx.fillText(text,x,y,width);
  };
  ctx.fillStyle="#fbf7eb";
  print("如弈   IfGo",60,88,49,320);
  ctx.textAlign="right";
  const next=line[0]?.color ?? record.moves[n]?.color ??
    (n ? 3-record.moves[n-1].color : record.initial_player ?? 1);
  print(t("share.frame",{size,n,side:t(next===1?"stone.black":"stone.white")}),1140,86,36,730);
  ctx.textAlign="left";
  ctx.fillStyle="#173e36";
  print(question.trim() || t("share.ask"),60,212,42,1080);
  ctx.save();
  ctx.translate(60,260);
  paintFace(ctx,side,size,margin,kit.surface);
  grid.forEach((color,p)=>{
    if (!color) return;
    const x=margin+(p%size)*cell, y=margin+Math.floor(p/size)*cell;
    paintStone(ctx,kit,x,y,cell,color,1,p);
    if (labels.has(p)) {
      ctx.textAlign="center"; ctx.textBaseline="middle";
      ctx.fillStyle=color===1?"white":"#0d3f34";
      print(String(labels.get(p)),x,y,Math.min(42,cell*.55),cell*.78);
    }
  });
  ctx.restore();
  steps.forEach((step,i)=>print(step,60+i%5*220,1394+54*Math.floor(i/5),27,204));
}
