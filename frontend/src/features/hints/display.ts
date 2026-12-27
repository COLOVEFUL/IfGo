import { coordName } from "../../domain/format";
import { rateText, winrateChange } from "../../domain/rates";
import { t } from "../../i18n";
import type { Assessment } from "../../move-grade";
import type { PositionHints, PlayedMove } from "../../types";

type DisplayHints = PositionHints & { played?: PlayedMove };

export type HintLabels = Record<string, ReturnType<typeof rowLabel>>;
export function rowLabel(
  point: number | null,
  size: number,
  color: number,
  after: number | null,
  before: number | null,
  result: Assessment | null,
  pending = false,
) {
  const value = before === null || after === null ? "—" : winrateChange(before, after, color);
  return {
    coordinate: point == null ? t("rv.pass_move") : coordName(point, size),
    grade: result?.grade ?? "",
    gradeLabel: result ? t(`hint.grade_${result.grade}`) : pending ? "…" : "—",
    loss: result?.byPoints ? t("hint.points_lost", { points: result.pointLoss.toFixed(1) }) : "",
    rate: after === null ? "—" : rateText(after, color),
    delta: value,
    sign: value.startsWith("+") ? "gain" : value.startsWith("−") ? "loss" : "",
  };
}

/** 预览期间只填补未返回的上一手和实战估值，不改首选与已冻结数值。 */
export function fillPreview(snapshot: DisplayHints, hint: DisplayHints) {
  let previous = false;
  let played = false;
  if (hint.move_count !== snapshot.move_count) return { previous, played };
  if (snapshot.previous?.before === "pending" && hint.previous && hint.previous.before !== "pending") {
    snapshot.previous = hint.previous;
    previous = true;
  }
  const move = snapshot.played;
  if (move?.winrate_black === null && hint.played?.n === move.n) {
    const { winrate_black, score_lead_black, failed, source } = hint.played;
    snapshot.played = { ...move, winrate_black, score_lead_black, failed, source };
    played = true;
  }
  return { previous, played };
}
