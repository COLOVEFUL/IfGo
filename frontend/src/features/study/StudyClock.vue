<script setup lang="ts">
import { computed } from "vue";
import { stateSynchronized } from "../../api";
import { fmtClock } from "../../domain/format";
import { t } from "../../i18n";
import type { DeskModel } from "../../screens/menu";
import { closeDialog } from "../../ui/dialog";
import UiButton from "../../ui/UiButton.vue";

const props = defineProps<{ model: DeskModel; resume: () => void; home?: () => void }>();
const game = computed(() => (props.model.game?.takeover ? null : props.model.game));
const active = computed(
  () =>
    stateSynchronized.value && !props.model.session?.paused && game.value && game.value.status !== "ended",
);
const message = computed(() => {
  if (!stateSynchronized.value) return t("study.verifying");
  if (props.model.session?.paused) return t("study.paused");
  const g = game.value;
  if (!g) return "";
  if (g.status === "ended") return t("study.ended");
  if (g.status === "scoring") return t("study.scoring");
  const side = t(g.to_play === 1 ? "stone.black" : "stone.white");
  const clock = g.clocks[g.to_play];
  if (clock.unlimited) return t("study.untimed", { side });
  const time = fmtClock(clock.display, clock.in_byo);
  return t("study.clock", {
    side,
    time: clock.in_byo ? t("study.byo", { time, n: clock.byo_periods }) : time,
  });
});

function back() {
  if (!active.value) return;
  if (!props.home) closeDialog();
  props.resume();
}
</script>

<template>
  <div
    v-if="message"
    class="study-clock"
    :class="{ timed: active && game?.status === 'playing' && !game.clocks[game.to_play].unlimited }"
  >
    <strong>{{ message }}</strong>
    <UiButton v-if="active" id="study-back-game" @click="back">
      {{ t(game?.status === "scoring" ? "study.back_score" : "study.back_game") }}
    </UiButton>
    <UiButton v-else-if="stateSynchronized && model.session?.paused" @click="home ? home() : closeDialog()">
      {{ t("menu.home") }}
    </UiButton>
  </div>
</template>

<style>
.study-clock {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: center;
  padding: 7px var(--study-pad);
  margin-bottom: 12px;
  background: var(--soft);
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  font-size: 14px;
  line-height: 1.45;
}
.study-clock.timed {
  background: #ffedc7;
  color: #553711;
}
.study-clock .btn {
  flex: none;
  max-width: 43%;
}
</style>
