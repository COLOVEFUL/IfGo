<script setup lang="ts">
import { ref } from "vue";
import type { GameState } from "../../types";
import { vote, type Verdict } from "../desk/advice";
import UiButton from "../../ui/UiButton.vue";
import { t } from "../../i18n";
import { useViewActions } from "../../ui/useViewActions";
const props = defineProps<{
  actions: { close: () => void; back: () => void; open: (first?: boolean) => void };
  game: GameState;
  model: string;
  who: string;
  line: string;
  takeover: boolean;
  error: boolean;
  returnSource: boolean;
  review: boolean;
}>();
const actions = useViewActions(props.actions);
const options:Verdict[]=["hard","right","easy"];
const selected = ref<Verdict>();
const persisted = ref(false);
function choose(answer:Verdict) {
  persisted.value = !!vote(props.game, props.model, answer);
  selected.value = answer;
}
</script>

<template>
  <h2>{{ t("play.result_title") }}</h2>
  <div class="body result-body">
    <div class="result-winner">{{ who }}</div>
    <div>{{ line }}</div>
    <div class="result-note">
      {{ t(takeover ? "play.unsaved_note" : error ? "save.failed_end" : "play.saved_note") }}
    </div>
  </div>
  <section v-if="game.mode === 'ai' && !takeover" class="opponent-feedback">
    <h3>{{ t("advice.prompt") }}</h3>
    <div class="seg" role="group" :aria-label="t('advice.prompt')">
      <UiButton v-for="option in options" :key="option" :data-vote="option" variant="choice"
        :pressed="selected===option" @click="choose(option)">{{ t(`advice.${option}`) }}</UiButton>
    </div>
    <small role="status" v-if="selected">{{ t(persisted ? "advice.saved" : "advice.session") }}</small>
  </section>
  <div class="actions">
    <UiButton id="dlg-close" @click="actions.close">{{ t("play.stay") }}</UiButton>
    <UiButton id="dlg-menu2" @click="actions.back">
      {{ t(returnSource ? "rv.return" : "play.back_menu") }}
    </UiButton>
    <UiButton variant="primary" v-if="review" id="dlg-review" @click="actions.open()">
      {{ t("practice.review") }}
    </UiButton>
    <UiButton v-if="review" id="dlg-first" @click="actions.open(true)">{{ t("first.start") }}</UiButton>
  </div>
</template>
