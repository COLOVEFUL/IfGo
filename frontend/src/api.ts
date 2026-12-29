import { untilExit } from "./app/lifetime";
import { shallowRef } from "vue";
import * as guards from "./generated/guards";
import { versionHeaders } from "./build";
/** REST + WebSocket 客户端；WS 事件通过 bus 广播。 */

import { StateOrder } from "./app/order";
import type { Command, BodyOf, ReplyOf, ErrPayload, HintData, SessionView, WsEvent } from "./types";
import { t } from "./i18n";

export const bus = new EventTarget();

/** 后端结构化错误（{code, args}，文案由 i18n.errText 本地化）。 */
export class ApiError extends Error {
  code: string;
  args: Record<string, unknown>;

  constructor(code: string, args: Record<string, unknown>) {
    super(code);
    this.code = code;
    this.args = args;
  }
}

export function onWs(listener: (ev: WsEvent) => void): () => void {
  const h = (e: Event) => listener((e as CustomEvent).detail);
  bus.addEventListener("ws", h, { signal: untilExit });
  return () => bus.removeEventListener("ws", h);
}

let ws: WebSocket | null = null;
// 连接打开不代表已拿到当前实例的完整状态，断线和序号缺口期间不能沿用旧棋钟。
export const stateSynchronized = shallowRef(false);
let analysisEngine: string | undefined;
let opened = false;
let wsTimer: ReturnType<typeof setInterval> | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | undefined;

/** 只有服务明确确认退出后才停止重连。 */
export function disconnectWs(): void {
  stateSynchronized.value = false;
  clearTimeout(reconnectTimer);
  if (wsTimer) clearInterval(wsTimer);
  if (ws) {
    ws.onmessage = ws.onopen = ws.onclose = null;
    ws.close();
    ws = null;
  }
}

export const order = new StateOrder();
function fire(data: WsEvent): void {
  bus.dispatchEvent(new CustomEvent("ws", { detail: data }));
}

let recovery: WebSocket | null = null;

async function recover(socket: WebSocket) {
  if (recovery === socket) return;
  recovery = socket;
  try {
    for (let n=0;n<2 && order.needsSnapshot();n++) {
      const state = await api<SessionView>("/api/state", undefined, AbortSignal.timeout(5000));
      if (ws !== socket) return;
      if (state.instance_id !== order.instance) break;
      const event = { ...state, type:"state" } as const;
      if (order.accept(event) === "apply") fire(event);
    }
    if (ws === socket && order.needsSnapshot()) socket.close();
    else if (ws === socket && socket.readyState === WebSocket.OPEN) stateSynchronized.value = true;
  } catch {
    if (ws === socket) socket.close();
  } finally {
    if (recovery === socket) recovery = null;
  }
}

export function connectWs(): void {
  stateSynchronized.value = false;
  clearTimeout(reconnectTimer);
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${proto}://${location.host}/ws`);
  const old = ws;
  const reconnecting = opened;
  ws = socket;
  old?.close();
  let handshake = true;
  socket.onmessage = (e) => {
    if (socket !== ws) return;
    try {
      let data = JSON.parse(e.data) as WsEvent;
      // 完整握手前保留无版本旧服务的只读展示，禁止其进入可信版本序列。
      if (!guards.WsEvent(data)) {
        if (data?.type === "state" && !order.instance && !("session" in data)
            && !("instance_id" in data) && guards.GameState((data as SessionView).game)) fire(data);
        return;
      }
      if (data.type === "state" || data.type === "clocks") {
        const outcome = order.accept(data,handshake);
        if (data.type === "state") handshake=false;
        if (outcome === "ignore") return;
        if (outcome === "recover") {
          stateSynchronized.value = false;
          void recover(socket);
          return;
        }
        // 初次连接可接续已核实的 HTTP 棋局。断线重连仍需等待本连接的完整快照。
        if (data.type === "state" || !reconnecting) stateSynchronized.value = !order.needsSnapshot();
        if (outcome === "restart") {
          analysisEngine = "restart";
          window.dispatchEvent(new Event("ifgo-instance"));
        }
      }
      if (data.type === "engine" || data.type === "engine_restarted") {
        const engine = data.engine.engine;
        const id = engine ? JSON.stringify([engine.engine_id,engine.backend,engine.model,engine.version,engine.exe]) : "";
        if (analysisEngine && analysisEngine !== id) data = { ...data, type:"engine_restarted" };
        analysisEngine=id;
      }
      fire(data);
    } catch { /* 仅接收完整消息 */ }
  };
  socket.onclose = () => {
    if (socket !== ws) return;
    stateSynchronized.value = false;
    if (wsTimer) clearInterval(wsTimer);
    reconnectTimer = setTimeout(connectWs,1500);
  };
  socket.onopen = () => {
    if (ws!==socket) return;
    if (opened) window.dispatchEvent(new Event("ifgo-reconnected"));
    opened=true;
    if (wsTimer) clearInterval(wsTimer);
    wsTimer=setInterval(()=>{
      if (socket.readyState===WebSocket.OPEN) socket.send(JSON.stringify({type:"ping"}));
    },25000);
  };
}
/** JSON 命令的请求体与成功响应均取自实际路由。流式请求使用单独的接收器。 */
export function command<K extends Command>(path: K, body: BodyOf<K>, signal?: AbortSignal) {
  return api<ReplyOf<K>>(path, body, signal);
}

export async function responseError(res:Response,path:string):Promise<never> {
  let detail: string | ErrPayload | string[] = `${res.status}`;
  try {
    const j = (await res.json()) as { detail?: string | ErrPayload | string[] };
    if (j.detail) detail = j.detail;
  } catch {
    /* ignore */
  }
  // 旧服务不认识保护入口。切勿退回会静默替换原局的旧 POST。
  if (path === "/api/app/exit" && [404, 405].includes(res.status)) {
    throw new ApiError("app.exit_unavailable", {});
  }
  if (path.startsWith("/api/session/") && [404, 405].includes(res.status) && typeof detail === "string") {
    throw new Error(t("save.legacy"));
  }
  // 结构化错误（{code,args}）→ ApiError；422 校验错误是数组，其余为字符串
  if (typeof detail === "object" && !Array.isArray(detail) && guards.ErrPayload(detail)) {
    throw new ApiError(detail.code, detail.args ?? {});
  }
  throw new Error(typeof detail === "string" ? detail : `${res.status}`);
}

export async function api<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  untilExit.throwIfAborted();
  const res = await fetch(path, {
    signal: signal ? AbortSignal.any([untilExit, signal]) : untilExit,
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { ...versionHeaders, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) await responseError(res,path);
  const data = await res.json();
  untilExit.throwIfAborted();
  const url = path.split("?")[0];
  const gate: Record<string,(v:unknown)=>boolean> = {
    "/api/state": guards.SessionView,
    "/api/session/new": guards.GameReply, "/api/session/takeover": guards.GameReply,
    "/api/session/trial": guards.GameReply, "/api/game/restore": guards.GameReply,
    "/api/game/retry-save": guards.SessionView, "/api/game/suspend": guards.SessionView,
    "/api/game/territory": guards.TerritoryData,
    "/api/review/practice": guards.PracticeReply,
    "/api/review/spar": guards.SparReply,
    "/api/review/alternative": guards.HumanComparison,
    "/api/review/strength": guards.StrengthSnapshot,
    "/api/growth": guards.GrowthBook,
    "/api/review/quick-strength": guards.FoxReference,
    "/api/storage/usage":guards.Usage, "/api/storage/clear":guards.Usage,
    "/api/notebook/marks": guards.Notebook, "/api/notebook/record": guards.Notebook,
    "/api/notebook/branch": guards.Notebook, "/api/notebook/edit": guards.Notebook,
    "/api/study/week": guards.WeeklyLog,
    "/api/study/due": guards.DueSummary,
    "/api/study/cards": guards.StudyCatalog, "/api/study/manage": guards.StudyCatalog,
    "/api/study/exercises": guards.Card, "/api/study/question": guards.Question,
    "/api/study/history": guards.Comparison, "/api/study/attempts": guards.Comparison,
    "/api/study/retry": guards.Comparison, "/api/study/export": guards.StudyExport,
    "/api/study/import": guards.StudyCatalog,
    "/api/review/snapshot": guards.ReviewControlReply, "/api/review/analyze": guards.ReviewControlReply,
  };
  if (url === "/api/state" && !order.instance && data && !("session" in data)) return data;
  if ((gate[url] && !gate[url](data)) ||
      (url === "/api/game/hint" && data !== null && !guards.HintPosition(data))) {
    throw new ApiError("review.invalid_result", {});
  }
  return data;
}

/** 推荐和只读变化图共用逐行解析，取消信号交给 fetch 关闭连接。 */
export async function* readAnalysis<T>(path: string, init: RequestInit): AsyncGenerator<T> {
  const headers = new Headers(init.headers);
  headers.set("X-IfGo-Build", versionHeaders["X-IfGo-Build"]);
  untilExit.throwIfAborted();
  const signal = init.signal ? AbortSignal.any([untilExit, init.signal]) : untilExit;
  const res = await fetch(path, { ...init, headers, signal });
  if (!res.ok) await responseError(res,path);
  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    untilExit.throwIfAborted();
    buffer += decoder.decode(value, { stream: !done });
    const lines = buffer.split("\n");
    buffer = done ? "" : lines.pop()!;
    for (const line of lines) {
      if (!line.trim()) continue;
      const data = JSON.parse(line) as Awaited<T> & { error?: ErrPayload };
      if (guards.ErrPayload(data?.error) && data.error) throw new ApiError(data.error.code, data.error.args);
      if (!(path.includes("/hint/stream") ? guards.HintFrame(data) : guards.VariationFrame(data))) {
        throw new ApiError("review.invalid_result", {});
      }
      yield data;
    }
    if (done) return;
  }
}

/** 按行接收推荐；取消 fetch 会关闭响应流，由后端终止对应引擎查询。 */
export async function streamHint(
  path: string, signal: AbortSignal, update: (hint: HintData) => void,
  isStale?: (signal: AbortSignal) => Promise<boolean>,
  validate?: (hint: HintData & { record_version?: string | null }) => void,
): Promise<void> {
  const controller = new AbortController();
  // 首批限时；之后只在 visits 增长时续期，正常长搜索没有固定总时限。
  let waitSeconds = 32;
  let deadline = setTimeout(() => controller.abort(), waitSeconds * 1000);
  const abort = () => controller.abort();
  signal.addEventListener("abort", abort, { once: true });
  if (signal.aborted) controller.abort();
  let latest: HintData | null = null;
  try {
    for await (const data of readAnalysis<Exclude<import("./types").HintLine, { error: unknown }>>(path, { signal: controller.signal })) {
      if (data.thinking !== (data.stop_reason == null)) throw new ApiError("review.invalid_result",{});
      validate?.(data);
      if (data.visits > (latest?.visits ?? 0)) {
        clearTimeout(deadline);
        waitSeconds = 17;
        deadline = setTimeout(() => controller.abort(), waitSeconds * 1000);
      }
      latest = data;
      update(data);
    }
    if (!latest) {
      // 悔棋等操作会先结束旧推荐流，再广播棋盘。首报前的空流可能只是局面已过期。
      if (signal.aborted || await isStale?.(controller.signal)) return;
      throw new ApiError("engine.not_ready", {});
    }
    if (latest.thinking) update({ ...latest, thinking: false, stop_reason: "error" });
  } catch (e) {
    if (signal.aborted) return;
    if (e instanceof ApiError && ["record.stale","review.invalid_result","engine.exited"].includes(e.code)) throw e;
    if (latest) update({ ...latest, thinking: false,
      stop_reason: controller.signal.aborted ? "idle" : "error" });
    else if (controller.signal.aborted) throw new ApiError("engine.analyze_timeout", { timeout: waitSeconds });
    else throw e;
  } finally {
    clearTimeout(deadline);
    signal.removeEventListener("abort", abort);
    controller.abort();
  }
}

export function hintProgress(h: HintData): string {
  if (h.retained) return t("hint.retained", { visits: h.visits });
  const key = h.thinking ? "hint.searching"
    : h.stop_reason === "error" ? "hint.interrupted"
    : h.stop_reason === "idle" ? "hint.stalled"
    : h.visits > h.ai_visits ? "hint.complete" : "hint.limited";
  return t(key, { visits: h.visits, budget: h.budget_visits });
}
