import { ref, shallowRef, watch, onScopeDispose } from "vue";
import { api, command } from "../../api";
import { isScreen } from "../../app/ports";
import { toast } from "../../ui/dialog";
import { t, errText } from "../../i18n";
import type { components } from "../../generated/api";
import type { PlayModel } from "../../screens/play";

type Book = components["schemas"]["Notebook"];
export function useBookmarks(model: PlayModel) {
  const book = shallowRef<Book>();
  const busy = ref(false);
  const loading = ref(false);
  const position = () => isScreen("play") && model.game?.status === "playing" &&
    !model.game.takeover && model.game.moves.length ? model.game.position_id : "";
  let reading = 0;
  const life = new AbortController();
  const { signal } = life;
  async function refresh() {
    const key = position();
    const id = ++reading;
    book.value = undefined;
    loading.value = !!key;
    if (!key) return;
    try {
      const result = await api<Book>("/api/notebook/marks?position_id=" + encodeURIComponent(key), undefined, signal);
      if (!signal.aborted && reading === id && key === position()) { book.value = result; return result; }
    } catch (e) {
      if (!signal.aborted && reading === id && key === position()) toast(errText(e), true);
    } finally {
      if (reading === id) loading.value = false;
    }
  }
  watch(position, refresh, { immediate:true });
  window.addEventListener("focus", refresh, { signal });
  onScopeDispose(() => life.abort());
  async function toggle(n: number) {
    const key = position();
    if (!key || busy.value || loading.value || signal.aborted) return;
    const loaded = book.value ?? await refresh();
    if (!loaded || signal.aborted || key !== position()) return;
    const enabled = !loaded.marks.includes(n);
    busy.value = true;
    try {
      const next = await command("/api/notebook/marks", { position_id:key, revision:model.revision,
        version:loaded.version, n, enabled }, signal);
      if (signal.aborted) return;
      if (key === position()) {
        reading++;
        loading.value = false;
        book.value = next;
        toast(t(enabled ? "notes.marked" : "notes.unmarked", { n }));
      } else void refresh();
    } catch (e) {
      if (!signal.aborted) { toast(errText(e),true); void refresh(); }
    } finally { busy.value = false; }
  }
  return {book, busy, loading, toggle};
}
