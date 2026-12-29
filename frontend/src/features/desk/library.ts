import type { Catalog, RecordItem } from "../../types";

export type CatalogView = Omit<Catalog, "revision" | "scanned" | "found"> &
  Partial<Pick<Catalog, "scanned" | "found">>;
function catalogView(result: Catalog, refresh: boolean): CatalogView {
  // 例行检查刚启动时仍带上轮的完成计数。只按可见内容更新列表，避免闪出 37/37 并丢失焦点。
  const { items, total, invalid, error, scanned = 0, found = 0 } = result;
  const pending = result.scanning && scanned < found;
  const scanning = pending || (result.scanning && (result.revision === 0 || refresh));
  return { items, total, invalid, error, scanning, ...(pending ? { scanned, found } : {}) };
}

/** 近期与完整列表共享一个读取者。取消后已完成的旧请求也不能重启轮询。 */
export function createLibrary(ports: {
  page: () => number;
  query?: () => string;
  locate?: (page:number)=>void;
  pageSize: number;
  owner: (request: number, recent: boolean) => () => boolean;
  api: typeof import("../../api").api;
  errText: typeof import("../../i18n").errText;
  desk: { catalog?: CatalogView; recent?: CatalogView; error: string; page: number };
  showRecords: (page: number) => Promise<void>;
}) {
  const { page, pageSize: PAGE, owner, api, errText, desk, showRecords } = ports;
  let indexRequest: AbortController | undefined;
  let listTimer: ReturnType<typeof setTimeout> | undefined;

  function stopList() {
    clearTimeout(listTimer);
    indexRequest?.abort();
    indexRequest = undefined;
  }

  async function listLibrary(request: number, recent: boolean, refresh = false): Promise<void> {
    clearTimeout(listTimer);
    indexRequest?.abort();
    const controller = (indexRequest = new AbortController());
    const mounted = owner(request, recent);
    const current = () =>
      !controller.signal.aborted && mounted();
    const offset = recent ? 0 : page() * PAGE;
    try {
      const data = await api<Catalog | RecordItem[]>(
        `/api/records?meta=true&offset=${offset}&limit=${recent ? 3 : PAGE}&refresh=${refresh}${recent ? "" : (ports.query?.() ?? "")}`,
        undefined,
        controller.signal,
      );
      if (!current()) return;
      const catalog = Array.isArray(data)
        ? {
            total: data.length,
            scanning: false,
            invalid: 0,
            error: false,
            scanned: data.length,
            found: data.length,
            revision: 0,
            items: data.slice(offset, offset + PAGE),
          }
        : data;
      if (!recent && !Array.isArray(data) && data.anchor_page!=null) ports.locate?.(data.anchor_page);
      else if (!recent && offset && offset >= catalog.total && !catalog.scanning) return showRecords(0);
      const result = catalogView(catalog, refresh);
      if (recent) desk.recent = result;
      else {
        desk.page = page();
        desk.catalog = result;
        desk.error = "";
      }
      if (!Array.isArray(data))
        listTimer = setTimeout(
          () => {
            if (current()) void listLibrary(request, recent);
          },
          catalog.scanning ? 160 : 4500,
        );
    } catch (e) {
      if (current() && !recent) desk.error = errText(e);
    }
  }
  return { listLibrary, stopList };
}
