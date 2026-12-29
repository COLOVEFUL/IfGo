import type { components } from "../../generated/api";
import type { Marker } from "../../board-art";
import type { MoveEstimate } from "../../types";
import type { Grade } from "../../move-grade";
import { coordName } from "../../domain/format";
import { rateText, winrateChange } from "../../domain/rates";
import { t } from "../../i18n";

type Wire = components["schemas"];
interface Choice {
  point: number | null;
  estimate?: MoveEstimate | null;
  loss?: number | null;
  grade?: Grade | null;
}

// 两个入口只共享展示。原谱使用打开时的评估，复练使用本次请求对应的已保存记录。
export interface Feedback {
  size: number;
  color: number;
  before: number;
  played: Choice;
  best: Choice;
  mine?: Choice;
}

export function studyFeedback(result: Wire["Comparison"], attempt?: Wire["Attempt"]): Feedback {
  const { answer, card } = result;
  const lead = answer.top.score_lead_black - answer.after.score_lead_black;
  const loss = Math.max(0, card.color === 1 ? lead : -lead);
  return {
    color: card.color,
    size: card.size,
    before: answer.before.winrate_black,
    played: { point: answer.played, estimate: answer.after, loss },
    best: { point: answer.best, estimate: answer.top },
    mine: attempt && attempt.action !== "reveal" ? attempt : undefined,
  };
}

export function feedbackMarks({ mine, played, best }: Feedback) {
  const marks = new Map<number, Marker>();
  if (mine && mine.point !== null) marks.set(mine.point, { label: t("practice.mymark"), kind: "mine" });
  if (played.point !== null) marks.set(played.point, { label: t("played.mark"), kind: "played" });
  if (best.point !== null) marks.set(best.point, { label: t("practice.topmark"), kind: "first" });
  return marks;
}

export function pointLabel(point: number | null, size: number) {
  return point === null ? t("rv.pass_move") : coordName(point, size);
}

export function feedbackRows(data: Feedback) {
  function row(choice: Choice, name: "mine" | "actual" | "best") {
    const win = choice.estimate?.winrate_black;
    const label =
      choice.grade === "preferred"
        ? t("practice.match")
        : choice.grade === "good"
          ? t("practice.good")
          : null;
    return {
      name: t(`practice.${name}`),
      point: pointLabel(choice.point, data.size),
      delta: win != null ? winrateChange(data.before, win, data.color) : null,
      rate: win != null ? rateText(win, data.color) : null,
      loss:
        name === "best"
          ? t("practice.baseline")
          : (label ?? (choice.loss == null ? "—" : t("practice.points", { x: choice.loss.toFixed(1) }))),
    };
  }
  return [...(data.mine ? [row(data.mine, "mine")] : []), row(data.played, "actual"), row(data.best, "best")];
}
