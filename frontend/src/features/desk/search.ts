import { reactive } from "vue";

const empty = () => ({player:"", since:"", until:"", size:"", winner:"", analysis:""});
export const search = reactive({ draft:empty(), query:"", expanded:false });
export function applyFilters(reset = false) {
  if (reset) search.draft = empty();
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(search.draft)) if (value.trim()) params.set(key,value.trim());
  search.query = params.size ? "&" + params.toString() : "";
}
