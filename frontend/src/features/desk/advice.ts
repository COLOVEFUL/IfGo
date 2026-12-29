import type { GameState } from "../../types";

export type Verdict = "hard" | "right" | "easy";
type Vote = { id:string; verdict:Verdict; model:string };
const memory = new Map<string, Vote>();
const key = (size:number, style:string) => "ifgo.opponent." + size + "." + style;

export function vote(game:GameState, model:string, verdict:Verdict) {
  if (game.takeover || game.status !== "ended" || game.mode !== "ai") return;
  const name = key(game.size,game.ai_style);
  const value = { id:game.difficulty, verdict, model };
  try {
    localStorage.setItem(name,JSON.stringify(value));
    memory.delete(name);
    return true;
  } catch { memory.set(name,value); return false; }
}

export function suggestion(size:number, style:string, choices:string[], model:string) {
  const name = key(size,style);
  let data = memory.get(name);
  if (!data) {
    try { data = JSON.parse(localStorage.getItem(name) ?? "null"); }
    catch { return; }
  }
  if (!data || !["hard","right","easy"].includes(data.verdict) || typeof data.model !== "string") return;
  const index = choices.indexOf(data.id);
  if (index < 0) return;
  const shift = data.verdict === "easy" ? 1 : data.verdict === "hard" ? -1 : 0;
  return { id:choices[Math.max(0,Math.min(index+shift,choices.length-1))], ...{
    verdict:data.verdict, changed: data.model !== model,
  }};
}
