import type { HintPosition, PlayedMove } from "../../types";
import type { ReviewFlow } from "./flow";

export function createHintController(flow: ReviewFlow, ports: {
  ApiError: typeof import("../../api").ApiError;
  errText: typeof import("../../i18n").errText;
  toast: typeof import("../../ui/dialog").toast;
  streamPositionHints: typeof import("../../hint-history").streamPositionHints;
  reviewQuickHint: typeof import("../../review-quick").reviewQuickHint;
  render: () => void;
  clearBoard: () => void;
  closePanel: () => void;
  enabled: () => boolean;
  visible: () => boolean;
}) {
  const { ApiError, errText, toast, streamPositionHints, reviewQuickHint, render, clearBoard, closePanel, enabled, visible } = ports;

  // 订阅归属于这次打开的棋谱及手数。独立于首报是否到达和当前 DOM。

  function hasSubscription(): boolean {
    return (
      !!flow.activeHint &&
      flow.activeHint.source === flow.detail &&
      flow.activeHint.moves === flow.curIdx &&
      !flow.activeHint.controller.signal.aborted
    );
  }

  function cancelSubscription(): void {
    flow.activeHint?.controller.abort();
    flow.activeHint = null;
  }


  // ── 复盘 AI 推荐：对照"我下的"与"AI 正着"（独立于整谱深度复盘） ──
  function playedMove(hint: HintPosition): PlayedMove | undefined {
    const n = hint.move_count + 1;
    const next = flow.detail?.moves[n - 1];
    if (!next) return;
    // 与推荐重合时共用同一次搜索。其他情况只取实战落子后的局面，不能拿当前根胜率代替。
    const match = next.color === hint.to_play ? hint.moves.find((m) => m.point === next.point) : undefined;
    const quick =
      flow.postMove &&
      flow.postMove !== "failed" &&
      flow.postMove.move_count === n &&
      flow.postMove.record_version === flow.detail?.record_version
        ? flow.postMove
        : null;
    const pass =
      next.color === hint.to_play &&
      next.point === null &&
      hint.pass_winrate_black != null &&
      hint.pass_score_lead_black != null
        ? { winrate_black: hint.pass_winrate_black, score_lead_black: hint.pass_score_lead_black }
        : null;
    // 两项数据必须取自同一份分析。旧服务没有停一手目差时，取整谱或落子后快搜。
    const estimate = match ?? pass ?? flow.analysis?.positions[n] ?? quick;
    const replies = quick?.recommend_pass ? [null] : (quick?.moves[0]?.pv ?? []);
    return {
      ...next,
      n,
      winrate_black: estimate?.winrate_black ?? null,
      source: match || pass ? "live" : flow.analysis?.positions[n] ? "full" : quick ? "quick" : undefined,
      score_lead_black: estimate?.score_lead_black ?? null,
      failed: !estimate && flow.postMove === "failed",
      pv: match?.pv?.length ? match.pv : [next.point, ...replies.slice(0, 20)],
    };
  }

  async function fetchHint(): Promise<void> {
    if (!flow.detail || flow.loading || !enabled() || !visible()) return;
    if (hasSubscription()) return;
    cancelSubscription();
    const source = flow.detail;
    const moves = flow.curIdx;
    const controller = new AbortController();
    flow.activeHint = { source, moves, controller };
    const isCurrent = () =>
      flow.activeHint?.controller === controller && enabled() && !flow.loading && hasSubscription();
    flow.postMove = null;
    let pending: Promise<void> | undefined;
    // 整谱还没算到且实战点不在候选中时，每次导航最多补一次快搜，不阻塞推荐流。
    const evaluateNext = async () => {
      try {
        const toPlay = 3 - source.moves[moves].color;
        const data = await reviewQuickHint(source, moves + 1, toPlay, controller.signal);
        if (!isCurrent()) return;
        flow.postMove = data;
      } catch (e) {
        if (!isCurrent()) return;
        if (e instanceof ApiError && e.code === "record.stale") flow.quickStale = true;
        flow.postMove = "failed";
      }
      render();
    };
    flow.hintStatus = "loading";
    render();
    try {
      await streamPositionHints(
        source,
        moves,
        controller.signal,
        (h) => {
          // 响应到达时已导航离开该局面 → 丢弃
          if (!isCurrent() || h.move_count !== moves) return false;
          flow.hintStatus = null;
          flow.hintData = h;
          if (h.previous?.before === "stale") flow.quickStale = true;
          if (!pending && playedMove(h)?.winrate_black === null) pending = evaluateNext();
          if (h.ownership?.length === source.size * source.size)
            flow.liveOwnership = h.ownership;
          render();
        },
        () => flow.analysis,
      );
    } catch (e) {
      if (!isCurrent()) return;
      // 同步撤销实战补算，不能在等候 N+1 时重新展示已作废的候选。
      cancelSubscription();
      flow.hintStatus = "error";
      if (
        e instanceof ApiError &&
        ["record.stale", "engine.exited", "review.invalid_result"].includes(e.code)
      ) {
        closePanel();
        flow.hintData = null;
        flow.liveOwnership = null;
        flow.postMove = null;
        flow.quickStale = e.code === "record.stale";
      }
      toast(errText(e), true);
      render();
    } finally {
      await pending;
      if (flow.activeHint?.controller === controller) flow.activeHint = null;
    }
  }

  /** 导航后同步推荐覆盖层：命中缓存直接上，否则清掉并按需拉取。 */
  function syncHints(): void {
    // 语言重建及同手数刷新复用仍在进行的订阅，避免丢失已显示的候选。
    if (enabled() && (hasSubscription() || (flow.hintData?.move_count === flow.curIdx && !flow.hintData.thinking)))
      return;
    cancelSubscription();
    if (!enabled()) return;
    flow.hintData = null;
    clearBoard();
    void fetchHint();
  }
  return { fetchHint, syncHints, playedMove, cancelSubscription };
}
