import { reactive } from "vue";
import type { RecordItem } from "../../types";
import type { Selection } from "../review/recent";

// 仅随本标签页生存。按版本确认，绝不把旧执色继承给同名新谱。
export const choices = reactive(new Map<string, Omit<Selection, "record">>());
export function chooseRecord(item: RecordItem, enabled: boolean) {
  if (!enabled) choices.delete(item.file);
  else choices.set(item.file, { file: item.file, version: item.record_version, opponent: "", mode: "ordinary", rank: "" });
}
