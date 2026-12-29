import type { components } from "../../generated/api";
import type { Card } from "./schedule";

type Entry = components["schemas"]["WeekEntry"];
const day = (date:Date) => new Date(date.getFullYear(),date.getMonth(),date.getDate()).getTime();

export function recap(cards:Card[], entries:Entry[], now:number) {
  const date = new Date(now * 1000);
  const first = new Date(date.getFullYear(), date.getMonth(), date.getDate()-6).getTime();
  const grouped = new Map<string, Map<number,Entry>>();
  for (const row of entries) {
    if (row.at*1000 < first || row.at > now) continue;
    const key = day(new Date(row.at*1000));
    const rows = grouped.get(row.edition) ?? new Map<number, Entry>();
    if (!rows.has(key)) rows.set(key,row);
    grouped.set(row.edition,rows);
  }
  return cards.flatMap(card=>{
    const rows = grouped.get(card.edition);
    if (!card.active || card.archived || !rows) return [];
    const days = [...rows.values()].sort((a,b)=>a.at-b.at);
    const samples = days.filter(x=>x.grade && x.loss !== null);
    const mistakes = samples.filter(x=>x.loss! >= 2);
    const last = samples[samples.length-1];
    const improved = mistakes.length && last && last.at > mistakes[mistakes.length-1]!.at &&
      (last.grade==="preferred" || last.grade==="good");
    const state: "week.improved" | "week.repeat" | "week.recent" = improved ? "week.improved" : mistakes.length>=2 ? "week.repeat" : "week.recent";
    return [{card, samples, state, recent:days[days.length-1]!.at}];
  }).sort((a,b)=>Number(a.state==="week.recent")-Number(b.state==="week.recent") || b.recent-a.recent);
}
