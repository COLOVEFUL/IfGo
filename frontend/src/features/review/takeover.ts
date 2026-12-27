import type { ReviewFlow } from "./flow";

export function createTakeover(flow: ReviewFlow, ports: {
  command: typeof import("../../api").command;
  protect: typeof import("../../session").protect;
  acceptGame: typeof import("../../session").acceptGame;
  carryReviewHints: typeof import("../../hint-history").carryReviewHints;
  viewOwner: typeof import("../../app/ports").viewOwner;
  errText: typeof import("../../i18n").errText;
  t: typeof import("../../i18n").t;
  toast: typeof import("../../ui/dialog").toast;
  updateButtons: () => void;
  showPlay: () => void;
  visible: () => boolean;
}) {
  const { command, protect, acceptGame, carryReviewHints, viewOwner, errText, t, toast, updateButtons, showPlay, visible } = ports;

  /** 棋盘点击与按钮共用接管流程，前者在同一请求中落下第一手。 */
  async function doTakeover(point?: number): Promise<void> {
    if (!flow.detail?.record_version || flow.loading || flow.takeoverPending) return;
    const source = flow.detail;
    const current = viewOwner();
    const request = flow.loadRequest;
    const moves = flow.curIdx;
    flow.takeoverPending = true;
    updateButtons();
    try {
      const decision = await protect("trial");
      if (!decision || !current() || request !== flow.loadRequest || moves !== flow.curIdx || !visible()) return;
      const snap = await command("/api/session/takeover", {
        ...decision,
        file: source.file,
        record_version: source.record_version,
        moves,
        point,
      });
      if (!current() || request !== flow.loadRequest || moves !== flow.curIdx || !visible()) return;
      acceptGame(snap, decision);
      carryReviewHints(flow.detail, snap);
      if (!snap.session?.trials) toast(t("rv.takeover_toast"));
      showPlay();
    } catch (e) {
      if (current() && visible() && request === flow.loadRequest && moves === flow.curIdx)
        toast(errText(e), true);
    } finally {
      flow.takeoverPending = false;
      updateButtons();
    }
  }
  return { doTakeover };
}
