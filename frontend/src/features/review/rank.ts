import type { components } from "../../generated/api";

export type Band = components["schemas"]["StrengthBand"];
export const profiles = ["5k","3d","9d"] as const;
export const ticks = Array.from({length:14},(_,i)=>i);

export function validBand(b:Band | null | undefined): b is Band {
  return !!b && [b.low,b.center,b.high].every(Number.isFinite) &&
    b.low >= 0 && b.low <= b.center && b.center <= b.high && b.high <= 13 && b.low < b.high;
}

// 保留 1K 到 1D 的完整一档，显示时才舍入，避免跨界生成 0 级。
export function rank(value:number) {
  if (!Number.isFinite(value) || value<0 || value>13) return "—";
  const n = Math.round((value+Number.EPSILON*13)*10);
  if (n<=40) return ((50-n)/10).toFixed(1)+"K";
  if (n<50) return "1.0K +"+((n-40)/10).toFixed(1);
  return ((n-40)/10).toFixed(1)+"D";
}

export function rankRange(b:Pick<Band,"low"|"high">) {
  const lo=rank(b.low), hi=rank(b.high);
  return lo===hi ? lo : lo+" – "+hi;
}
