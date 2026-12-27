import type { RecordDetail } from "../../types";

export type ReviewCursor = Pick<RecordDetail, "file" | "black" | "white"> & {
  size?: number;
  moves: number;
  total: number;
  version?: string;
};
export const CURSOR_KEY = "ifgo.review";

export function createCursor(send: (entry:{file:string;record_version:string;moves:number})=>void, aborted:()=>boolean) {
  let saveCursorTimer: ReturnType<typeof setTimeout> | undefined;
  let pendingCursor: { file: string; record_version: string; moves: number } | null = null;

  function flushCursor(): void {
    clearTimeout(saveCursorTimer);
    if (!pendingCursor) return;
    if (aborted()) {
      pendingCursor = null;
      return;
    }
    const cursor = pendingCursor;
    pendingCursor = null;
    // 离开页面时仍允许当前手数写回本机索引。旧服务缺字段时仅使用原有标签页记忆。
    send(cursor);
  }

  function schedule(file:string, record_version:string, moves:number) {
    clearTimeout(saveCursorTimer);
    pendingCursor = { file, record_version, moves };
    saveCursorTimer = setTimeout(flushCursor, 350);
  }
  return {flushCursor, schedule};
}

/** 当前标签页的复盘进度独立于试下的接管位置，刷新后也能从菜单继续。 */
export function readCursor(detail: RecordDetail | null, curIdx: number, savedValue:()=>string | null): ReviewCursor | null {
  if (detail) {
    const { file, black, white, size, moves } = detail;
    return {
      file,
      black,
      white,
      size,
      moves: curIdx,
      total: moves.length,
      version: detail.record_version ?? "",
    };
  }
  try {
    const saved = JSON.parse(savedValue() ?? "null") as ReviewCursor | null;
    if (
      saved &&
      typeof saved.file === "string" &&
      typeof saved.black === "string" &&
      typeof saved.white === "string" &&
      Number.isInteger(saved.moves) &&
      Number.isInteger(saved.total) &&
      saved.moves >= 0 &&
      saved.moves <= saved.total
    ) {
      return saved.version ? saved : { ...saved, moves: 0, version: "" };
    }
  } catch {
    /* 存储不可用时仍可在当前页面往返 */
  }
  return null;
}
