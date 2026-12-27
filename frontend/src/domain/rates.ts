export function sideWinrate(black: number, color: number): number {
  return Math.max(0, Math.min(1, color === 1 ? black : 1 - black));
}

export function rateText(black: number, color: number): string {
  return `${(sideWinrate(black, color) * 100).toFixed(1)}%`;
}

/** 始终以落子方比较前后局面，先做差再取一位小数，极小变化统一显示 0.0。 */
export function winrateChange(before: number, after: number, color: number): string {
  const diff = sideWinrate(after, color) - sideWinrate(before, color);
  const tenths = Math.round(Math.abs(diff) * 1000 + 1e-9);
  return tenths === 0 ? "0.0" : `${diff > 0 ? "+" : "−"}${(tenths / 10).toFixed(1)}`;
}
