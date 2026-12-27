import type { GameState } from "../../types";
import { beforeLastStone } from "../../domain/format";

/** 按调用时的局面发命令。悔棋的防重锁跨组件重挂保持。 */
export function createPlayCommands(ports: {
  gameNow: () => GameState | null;
  revisionOf: () => string | undefined;
  visible: () => boolean;
  api: typeof import("../../api").api;
  command: typeof import("../../api").command;
  ApiError: typeof import("../../api").ApiError;
  t: typeof import("../../i18n").t;
  errText: typeof import("../../i18n").errText;
  toast: typeof import("../../ui/dialog").toast;
}) {
  const { gameNow, revisionOf, visible, command, api, ApiError, t, errText, toast } = ports;
  function requireRevision(revision: string | undefined = revisionOf()) {
    if (!revision) throw new ApiError("game.stale", {});
    return revision;
  }
  let undoPending = false;

  async function doUndo(): Promise<void> {
    const state = gameNow();
    if (undoPending || !state || !canUndo(state)) return;
    const original = state;
    undoPending = true;
    try {
      const r = await command("/api/game/undo", { revision: requireRevision() });
      if (!r.ok) {
        toast(t("play.no_undo"));
        return;
      }
      if (original.takeover && original.last_move === null && r.undid === 1) {
        // 旧服务仍在运行时仅撤一手。每次补退前核对原对局及完整前缀，避免误撤新棋。
        const target = beforeLastStone(original.moves);
        for (let n = original.moves.length - 1; n > target; n--) {
          const { game } = await api<{ game: GameState | null }>("/api/state");
          if (
            !visible() ||
            !game?.takeover ||
            game.id !== original.id ||
            game.status !== "playing" ||
            game.moves.length !== n ||
            game.moves.some(
              (m, i) => m.color !== original.moves[i].color || m.point !== original.moves[i].point,
            )
          )
            break;
          const more = await command("/api/game/undo", { revision: requireRevision() });
          if (!more.ok || more.undid !== 1) break;
        }
      }
      // 由 WS 的新局面统一刷新，避免迟到的 HTTP 响应擦掉已经更新的两层标记。
    } catch (e) {
      toast(errText(e), true);
    } finally {
      undoPending = false;
    }
  }

  async function doPass(): Promise<void> {
    if (!isHumanTurn()) return;
    try {
      await command("/api/game/pass", { revision: requireRevision() });
      toast(t("play.passed"));
    } catch (e) {
      toast(errText(e), true);
    }
  }

  /** 主动点目：引擎判定死活后，在右栏预览结果。 */
  async function doScore(): Promise<void> {
    const state = gameNow();
    if (!state || state.status !== "playing") return;
    try {
      toast(t("play.scoring_toast"));
      await command("/api/game/score", { revision: requireRevision() });
    } catch (e) {
      toast(errText(e), true);
    }
  }

  function canUndo(game: GameState): boolean {
    return (
      game.status === "playing" && game.moves.some((m) => game.mode !== "ai" || m.color === game.human_color)
    );
  }

  /** 是否轮到"人"落子（人机模式下 AI 回合不显示推荐） */
  function isHumanTurn(): boolean {
    const state = gameNow();
    if (!state || state.status !== "playing") return false;
    return state.mode !== "ai" || state.to_play === state.human_color;
  }

  function canDecideScore(revision: string) {
    return visible() && !!revision && gameNow()?.status === "scoring" && revision === revisionOf();
  }

  async function doResume(revision: string): Promise<void> {
    if (!canDecideScore(revision)) return;
    try {
      await command("/api/game/resume", { revision: requireRevision(revision) });
    } catch (e) {
      toast(errText(e), true);
    }
  }
  return { requireRevision, doUndo, doPass, doScore, canUndo, isHumanTurn, canDecideScore, doResume };
}
