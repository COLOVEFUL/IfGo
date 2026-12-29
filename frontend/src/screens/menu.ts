import { createLibrary, type CatalogView } from "../features/desk/library";
export type { CatalogView } from "../features/desk/library";
import { isScreen, nextView, viewOwner, refreshNav, setEngineStatus, showScreen } from "../app/ports";
import { untilExit } from "../app/lifetime";
import { nextTick, shallowReactive } from "vue";
import { navigation } from "../app/ports";
import { applyFilters, search } from "../features/desk/search";
import { leaveImportView } from "../record-import";
import type { SessionInfo, WsEvent } from "../types";
/** 主菜单：新对局 / 继续对局 / 棋谱库 / 引擎管理。 */

import { api, command, onWs, order } from "../api";
import { errPayloadText, errText, t } from "../i18n";
import { defaultAiStyle } from "../difficulty";
import { times, type Preset, type NewGameOptions } from "../features/desk/useNewGame";
import { currentGame, syncMenuGame } from "./play";
import { currentReview, hasReviewSource } from "./review";
import { paintBowl } from "../board-art";
import { kit } from "../kit";
import NewGame from "../features/desk/NewGame.vue";
import type { MenuState, EnginePackageInfo, EngineStatus, GameState, RecordItem } from "../types";
import { acceptGame, protect, refreshSaveNotice, restoreGame, restoreTrial, session } from "../session";
import { closeDialog, showDialog, toast } from "../ui/dialog";

const sel = { size: 19, diff: "10k", color: 1, time: "standard" };
let chosenStyle: GameState["ai_style"] | null = null;
let panelMode: "engine" | "records" = "engine";
let menuRequest = 0;
let opening = 0;
let setupRequest: AbortController | undefined;

function endSetup(): void {
  ++opening;
  setupRequest?.abort();
  setupRequest = undefined;
}

export function deactivateMenu(): void {
  ++menuRequest;
  endSetup();
  stopList();
}

const previousSettings = new Map<string, Preset>();

function savedPreset(mode: string): Preset | undefined {
  const saved = previousSettings.get(mode);
  if (saved) return saved;
  try {
    const preset = JSON.parse(localStorage.getItem("ifgo.start." + mode) ?? "null");
    if (
      preset &&
      [9, 13, 19].includes(preset.size) &&
      [7.5, 6.5, 0.5].includes(preset.komi) &&
      times.some((x) => x.id === preset.time) &&
      [1, 2].includes(preset.color) &&
      ["rank", "human"].includes(preset.style) &&
      typeof preset.diff === "string" &&
      typeof preset.black === "string" &&
      typeof preset.white === "string"
    )
      return preset;
  } catch {
    /* 禁用本地存储时只保留当前页面的设置。 */
  }
}

// 页面只跟踪快照替换，避免将盘面、着手序列和所有候选深层代理。
export interface DeskModel {
  game: GameState | null;
  session?: SessionInfo;
  review: string;
  recent?: CatalogView;
  catalog?: CatalogView;
  page: number;
  library: boolean;
  error: string;
  status?: MenuState;
  switching: string | null;
  installing: boolean;
  expanded: boolean | null;
  progress: Record<string, Extract<WsEvent, { type: "download" }>>;
}
export const desk = shallowReactive<DeskModel>({
  game: null,
  review: "",
  library: false,
  error: "",
  page: 0,
  switching: null,
  installing: false,
  expanded: null,
  progress: {},
});
export const actions = {
  pageSize: 30,
  search(reset: boolean) {
    const before=search.query;
    applyFilters(reset);
    if (before!==search.query) desk.catalog=undefined;
    navigation.fromLibrary = "";
    void showRecords(0);
  },
  page: showRecords,
  resume: () => {
    if (currentGame()?.status !== "ended" && currentGame()) showScreen("play");
  },
  start: showNewGame,
  open: openRow,
  human: () => downloadHuman(),
  home: () => showScreen("menu", "engine"),
  expand: (v: boolean) => {
    desk.expanded = v;
  },
  restore: restoreGame,
  trial: restoreTrial,
  saved: (file: string, first = false, version?:string) => {
    const detail = first ? {file,first,version} : version ? {file,moves:0,version} : file;
    window.dispatchEvent(new CustomEvent("open-review", { detail }));
    showScreen("review");
  },
  review: () => {
    const source = currentReview() ?? currentGame()?.review_source;
    if (!source || !hasReviewSource(source.file)) return;
    window.dispatchEvent(
      new CustomEvent("open-review", { detail: { ...source, version: source.version ?? "" } }),
    );
    showScreen("review");
  },
  async select(id: string) {
    if (desk.switching || desk.installing) return;
    const owner = opening;
    desk.switching = id;
    try {
      await command("/api/engines/select", { id });
    } catch (e) {
      if (owner === opening) toast(errText(e), true);
    } finally {
      desk.switching = null;
      if (opening === owner) void refreshMenu();
    }
  },
  async install(pkg: EnginePackageInfo) {
    if (desk.switching || desk.installing) return;
    const owner = opening;
    desk.installing = true;
    try {
      await command("/api/engines/download", { ids: pkg.missing.map((m) => m.id) });
      if (owner === opening) toast(t("dl.started"));
    } catch (e) {
      if (owner === opening) toast(errText(e), true);
    } finally {
      desk.installing = false;
      if (opening === owner) void refreshMenu();
    }
  },
  async recheck() {
    const owner = opening;
    try {
      const status = await api<EngineStatus>("/api/engines/status");
      if (owner !== opening) return;
      setEngineStatus(status);
      void refreshMenu();
    } catch (e) {
      if (owner === opening) toast(errText(e), true);
    }
  },
};
export type DeskActions = typeof actions;

export function initMenu(): void {
  deactivateMenu();
  refreshSaveNotice();
}

export function refreshResume(): void {
  const game = currentGame();
  desk.game = game ? { ...game } : null;
  desk.session = session;
  if (!isScreen("menu")) return;
  const review = currentReview();
  refreshNav();
  desk.review = "";
  const source = review ?? game?.review_source;
  const names = review ?? game?.names;
  if (source && names && hasReviewSource(source.file)) {
    const progress = review ? review.moves + " / " + review.total : t("menu.move_n", { n: source.moves });
    const size = review ? review.size : game?.size;
    desk.review = [
      size && t("board.lines", { n: size }),
      progress,
      t("menu.vs", { black: names.black, white: names.white }),
    ]
      .filter(Boolean)
      .join(" · ");
  }
  paintBowl(
    document.getElementById("home-bowl") as HTMLCanvasElement,
    kit,
    session?.paused?.to_play ?? (game && !game.takeover ? game.to_play : 1),
  );
}

window.addEventListener("ifgo-kit", refreshResume, { signal: untilExit });

function showLibraryView(library: boolean) {
  if (untilExit.aborted) return;
  if (desk.library !== library) {
    nextView();
    leaveImportView();
    endSetup();
  }
  desk.library = library;
  refreshNav();
}

export async function refreshMenu(focus?: "engine" | "records"): Promise<void> {
  panelMode = focus ?? panelMode;
  if (!isScreen("menu")) return;
  showLibraryView(panelMode === "records");
  const request = ++menuRequest;
  const previous = currentGame();
  const previousClocks = previous?.clocks;
  const previousSession = session;
  if (panelMode === "engine") libraryPage = 0;
  refreshResume();
  try {
    const st = await api<MenuState>("/api/state");
    if (request !== menuRequest || !isScreen("menu")) return;
    // 等待 HTTP 期间若已收到新 WS 快照，不能把新局面退回旧手数。
    if (currentGame() === previous && session === previousSession && order.http(st)) {
      // clocks 消息更新对象内的钟面，不会替换整个对局。保留等待时收到的新余时。
      if (
        previous &&
        st.game &&
        previous.clocks !== previousClocks &&
        st.game.id === previous.id &&
        st.session?.revision === previousSession?.revision
      ) {
        st.game.clocks = previous.clocks;
      }
      syncMenuGame(st.game, st.session);
    }
    refreshResume();
    if (panelMode === "records") return showRecords();
    if (st.session) void listLibrary(request, true);
    desk.status = st;
  } catch {
    /* 后端未就绪 */
  }
  if (request === menuRequest && panelMode === "records") await showRecords();
}

// ── 新对局 ──
async function downloadHuman(source?: HTMLButtonElement): Promise<void> {
  if (desk.installing || desk.switching) return;
  const serial = opening;
  const current = () =>
    serial === opening &&
    panelMode === "engine" &&
    (!source || source.isConnected) &&
    !document.querySelector("dialog[open]");
  desk.installing = true;
  if (source) source.disabled = true;
  try {
    await command("/api/engines/download", { ids: ["human-model"] });
    // 只关闭发起下载的开局窗。后台下载本身可以跨屏继续。
    if (!current()) return;
    if (source) closeDialog();
    toast(t("dl.started"));
    void refreshMenu();
  } catch (e) {
    if (current()) toast(errText(e), true);
  } finally {
    desk.installing = false;
    if (source?.isConnected) source.disabled = false;
  }
}

async function showNewGame(mode: "ai" | "pvp"): Promise<void> {
  leaveImportView();
  nextView();
  let setup: MenuState;
  const serial = ++opening;
  setupRequest?.abort();
  setupRequest = new AbortController();
  try {
    setup = await api<MenuState>("/api/state", undefined, setupRequest.signal);
    if (serial !== opening || panelMode !== "engine" || document.querySelector("dialog[open]")) return;
  } catch (e) {
    if (serial !== opening) return;
    toast(errText(e), true);
    return;
  }
  if (!isScreen("menu")) return;
  const es = { ...setup.engine, downloading: setup.downloading };
  setEngineStatus(es);
  const options: NewGameOptions = {
    mode,
    es,
    known: !!setup.board_sizes,
    sizes: setup.board_sizes ?? [19],
    initial: { ...sel, style: chosenStyle ?? defaultAiStyle(es) },
    previous: savedPreset(mode),
    cancel: closeDialog,
    download: downloadHuman,
    remember(draft, explicitStyle) {
      const { size, diff, time, color } = draft;
      Object.assign(sel, { size, diff, time, color });
      if (explicitStyle) chosenStyle = draft.style;
    },
    async start(draft, mounted) {
      const owner = viewOwner();
      const current = () => mounted() && owner() && opening === serial;
      try {
        if (!setup.session?.revision) throw new Error(t("save.legacy"));
        const decision = await protect("new");
        if (!decision || !current()) return;
        const game = await command("/api/session/new", {
          ...decision,
          mode,
          size: draft.size,
          difficulty: draft.diff,
          ai_style: draft.style,
          human_color: draft.color === 2 ? 2 : 1,
          time_preset: draft.time,
          teaching: mode==="ai" && draft.time === "free" && !!draft.teaching,
          komi: draft.komi,
          black_name: draft.black || t("play.default_black"),
          white_name: draft.white || t("play.default_white"),
        });
        acceptGame(game, decision);
        if (!current()) return;
        const preset = { ...draft, black: game.names.black, white: game.names.white };
        delete preset.teaching;
        previousSettings.set(mode, preset);
        try {
          localStorage.setItem("ifgo.start." + mode, JSON.stringify(preset));
        } catch {
          /* 仅内存 */
        }
        closeDialog();
        showScreen("play");
      } catch (e) {
        if (current()) toast(errText(e), true);
      }
    },
  };
  showDialog(NewGame, { ...options });
}

// ── 棋谱库 ──
let libraryPage = 0;
const { listLibrary, stopList } = createLibrary({
  query: () => search.query + (navigation.fromLibrary ? "&anchor="+encodeURIComponent(navigation.fromLibrary) : ""),
  locate: page=>{ libraryPage=page; },
  page: () => libraryPage, pageSize: actions.pageSize, api, errText, desk, showRecords,
  owner(request, recent) {
    const target = document.getElementById(recent ? "home-recent" : "menu-panel")!;
    return () => request === menuRequest && target.isConnected && isScreen("menu");
  },
});

function openRow(r: RecordItem): void {
  navigation.fromLibrary = desk.library && (search.query || libraryPage) ? r.file : "";
  window.dispatchEvent(
    new CustomEvent("open-review", {
      detail: { file: r.file, moves: r.cursor ?? 0, version: r.record_version },
    }),
  );
  showScreen("review");
}

async function showRecords(page = libraryPage, refresh = false): Promise<void> {
  if (untilExit.aborted) return;
  const request = ++menuRequest;
  libraryPage = Math.max(0, page);
  panelMode = "records";
  showLibraryView(true);
  // 后台引擎状态和扫描刷新沿用当前页，保留已聚焦的行与滚动位置。
  const keep = !!desk.catalog && desk.page === libraryPage;
  if (!keep) {
    // 翻页移除发起导入的列表。真正离开时立即让出界面，共享进度轮询不应解锁。
    leaveImportView();
    desk.catalog = undefined;
  }
  desk.error = "";
  await listLibrary(request, false, refresh);
  if (request === menuRequest && navigation.fromLibrary && isScreen("menu")) {
    await nextTick();
    if (request !== menuRequest || !desk.library) return;
    const target = [...document.querySelectorAll<HTMLButtonElement>("#screen-menu [data-f]")].find(b => b.dataset.f === navigation.fromLibrary);
    navigation.fromLibrary = "";
    (target ?? document.getElementById("lib-filter"))?.focus();
    return;
  }
  if (!keep && request === menuRequest)
    document.querySelector<HTMLElement>("#screen-menu .menu-main")!.scrollTop = 0;
}

// 两个包可能共用一个下载项，所有对应行都要更新，错误只提示一次。
onWs((ev) => {
  if (ev.type !== "download") return;
  if (ev.phase === "error" && ev.error) toast(errPayloadText(ev.error), true);
  desk.progress = { ...desk.progress, [ev.id]: ev };
});
