import { boards, pieces, signals } from "../../kit";
import { tones } from "../../sound-options";

const fields = ["lang", "kit", "sounds", "boardScale", "recent", "replies", "start.ai", "start.pvp"] as const;
type Key = typeof fields[number];
type Values = Record<Key, string | null>;
export type Preferences = { version: 1; values: Values };

function objectWith(data: unknown, keys: readonly string[]): data is Record<string, unknown> {
  return !!data && typeof data === "object" && !Array.isArray(data) &&
    Object.keys(data).length === keys.length && keys.every(k=>Object.prototype.hasOwnProperty.call(data,k));
}

function has(items: readonly unknown[], value: unknown) { return items.includes(value); }
function accepts(key: Key, value: unknown) {
  if (value === null) return true;
  if (typeof value !== "string") return false;
  switch (key) {
    case "lang": return has(["en", "zh"], value);
    case "recent": return has(["1","2","5"], value);
    case "replies": return has(["10","20"], value);
    case "boardScale": return /^(-[1-8]|[0-2])$/.test(value);
  }
  const obj: unknown = JSON.parse(value);
  if (key === "kit") return objectWith(obj, ["surface","piece","signal"]) &&
    has(boards,obj.surface) && has(pieces,obj.piece) && has(signals,obj.signal);
  if (key === "sounds") return objectWith(obj,["stone","capture"]) &&
    has(tones,obj.stone) && has(tones,obj.capture);
  return objectWith(obj,["size","color","komi","style","time","diff","black","white"]) &&
    has([9,13,19],obj.size) && has([1,2],obj.color) && has([0.5,6.5,7.5],obj.komi) &&
    has(["rank","human"],obj.style) && has(["standard","blitz","long","free"],obj.time) &&
    has(["20k","15k","10k","5k","1k","1d","3d","5d","7d","9d","max"],obj.diff) &&
    (key !== "start.ai" || obj.style !== "rank" ||
      has(["15k","10k","5k","1k","1d","3d","max"],obj.diff)) &&
    [obj.black,obj.white].every(n=>typeof n==="string");
}

export function validatePreferences(data: unknown): Preferences {
  if (objectWith(data,["version","values"]) && data.version === 1 && objectWith(data.values,fields)) {
    const values = data.values;
    if (fields.every(k=>accepts(k,values[k]))) return {version:1,values:values as Values};
  }
  throw new TypeError();
}

function snapshot(storage: Storage) {
  return Object.fromEntries(fields.map(k=>[k,storage.getItem("ifgo."+k)])) as Values;
}

export function exportPreferences(storage: Storage): Preferences {
  return validatePreferences({version:1,values:snapshot(storage)});
}

export function replacePreferences(storage: Storage, data: unknown) {
  const {values}=validatePreferences(data);
  const original=snapshot(storage);
  const written: Key[]=[];
  function apply(k: Key, value: string|null) {
    if (value===null) storage.removeItem("ifgo."+k);
    else storage.setItem("ifgo."+k,value);
  }
  try {
    for (const k of fields) {
      if (original[k]===values[k]) continue;
      apply(k,values[k]);
      written.push(k);
      if (storage.getItem("ifgo."+k)!==values[k]) throw new Error();
    }
  } catch (e) {
    for (const k of written.reverse()) {
      try { apply(k,original[k]); } catch { /* 其他已写入的键仍需尝试恢复。 */ }
    }
    throw e;
  }
}
