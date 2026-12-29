import type { components } from "../../generated/api";
import { lang, t } from "../../i18n";

export type Card = components["schemas"]["Card"];

/** 排期只比较绝对秒。当地日期跨日或夏令时变化都不参与到期判断。 */
export function studyTime(seconds: number) {
  return new Date(seconds * 1000).toLocaleString(lang() === "zh" ? "zh-CN" : "en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
}

export function scheduleText(card: Card, now: number) {
  if (card.archived) return t("study.in_archive");
  if (!card.active) return t("study.old");
  return card.due <= now ? t("study.today") : t("study.next", { date: studyTime(card.due) });
}

// 同源页面只通知目录有变化，收件页自行向本机服务核对，不传题目或个人信息。
export function studyChannel() {
  try {
    return new BroadcastChannel("ifgo.study");
  } catch {
    return null;
  }
}
