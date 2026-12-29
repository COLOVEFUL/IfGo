import type { Card } from "./schedule";

export type Outcome = "answered" | "pending" | "skipped" | "revealed";
export function dueBatch(cards: Card[], now: number) {
  return cards.filter(c => c.active && !c.archived && c.due <= now)
    .sort((a, b) => a.due - b.due || a.created - b.created || a.edition.localeCompare(b.edition))
    .slice(0, 3);
}

export function sameTicket(a: Card, b: Card) {
  return a.exercise === b.exercise && a.edition === b.edition && a.revision === b.revision &&
    a.due === b.due && b.active && !b.archived;
}

export function totals(results: Outcome[]) {
  const count = (kind: Outcome) => results.filter(value => value === kind).length;
  return { answered: count("answered") + count("pending"), pending: count("pending"),
    skipped: count("skipped"), revealed: count("revealed") };
}
