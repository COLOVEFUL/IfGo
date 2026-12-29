<script setup lang="ts">
import UiButton from "../../ui/UiButton.vue";
import { isScreen } from "../../app/ports";
import { stateSynchronized } from "../../api";
import RecordImport from "../../ui/RecordImport.vue";
import { useViewActions } from "../../ui/useViewActions";
import { computed } from "vue";
import { t } from "../../i18n";
import Icon from "../../ui/Icon.vue";
import { difficultyLabel } from "../../difficulty";
import { restoringTrial, restoringGame, gameClocks, savedInfo, trialInfo } from "../../session";
import type { DeskModel, DeskActions } from "../../screens/menu";
import Records from "./Records.vue";
const noRows = { items:[], total:0, scanning:false, invalid:0, error:false };
import StorageDialog from "../storage/StorageDialog.vue";
import DuePractice from "../study/DuePractice.vue";
import StudyDialog from "../study/StudyDialog.vue";
import { showDialog } from "../../ui/dialog";
import EnginePanel from "./EnginePanel.vue";

const props = defineProps<{ model: DeskModel; actions: DeskActions }>();
const actions = useViewActions(props.actions, () => isScreen("menu") && !props.model.library);
const libraryActions = useViewActions(props.actions, () => isScreen("menu") && props.model.library);
const game = computed(() => props.model.game);
const finished = computed(() => {
  if (props.model.session?.finishing || game.value?.takeover) return;
  if (game.value && game.value.status !== "ended") return;
  return props.model.session?.saved_record ?? (game.value?.saved_file ? { file:game.value.saved_file, record_version:undefined } : undefined);
});
const paused = computed(() => props.model.session?.paused);
const active = computed(() => (game.value?.status !== "ended" ? game.value : null));
const playing = computed(() => (active.value?.takeover ? null : active.value));
const trials = computed(() => props.model.session?.trials ?? []);
const currentTrial = computed(() => trials.value.find((x) => x.id === active.value?.id));
const welcome = computed(() => !paused.value && !playing.value);
const clock = computed(() =>
  playing.value?.status === "playing" && !playing.value.clocks["1"].unlimited
    ? stateSynchronized.value ? gameClocks(playing.value) : t("study.verifying")
    : "",
);
function turn(s: { to_play: number; status: string }) {
  return s.status === "scoring"
    ? t("save.scoring")
    : t("save.turn", { color: t(s.to_play === 1 ? "stone.black" : "stone.white") });
}
const label = computed(() => {
  const g = active.value;
  if (!g) return "";
  if (currentTrial.value) return trialInfo(currentTrial.value, g);
  const mode =
    g.mode === "ai"
      ? t("menu.resume_ai", {
          diff: difficultyLabel(g.difficulty, g.ai_style),
          color: t(g.human_color === 1 ? "common.black_stone" : "common.white_stone"),
        })
      : t(g.takeover ? "play.chip_takeover" : "menu.resume_pvp");
  return [
    t("board.lines", { n: g.size }),
    mode,
    t("menu.move_n", { n: g.moves.length + 1 }),
    t("menu.vs", g.names),
  ].join(" · ");
});
</script>
<template>
  <div class="menu-main">
    <section class="desk-top">
      <div class="desk-hero">
        <canvas width="610" height="610" class="bowl" id="home-bowl" aria-hidden="true"></canvas>
        <div id="formal">
          <button id="card-paused" :disabled="restoringGame" :hidden="!paused" @click="actions.restore()">
            <template v-if="paused">
              <strong
                >{{ t(model.session?.recovered ? "save.recovered" : "save.paused") }} ·
                {{ t("menu.vs", paused.names) }}</strong
              >
              <span class="desk-turn">{{ turn(paused) }}</span
              ><small>{{ savedInfo(paused, false) }}</small>
              <span class="save-cta">{{ t(paused.status === "scoring" ? "save.score" : "save.play") }}</span>
            </template>
          </button>
          <div id="welcome" :hidden="!welcome">
            <h1>{{ t("menu.slogan") }}</h1>
          </div>
        </div>
      </div>
      <div id="research" :hidden="!model.review && !trials.length && !active?.takeover">
        <h2>{{ t("menu.study") }}</h2>
        <button class="resume-link" id="card-resume-review" :hidden="!model.review" @click="actions.review">
          <Icon name="records" /><span
            ><strong>{{ t("menu.resume_review") }}</strong
            ><small>{{ model.review }}</small></span
          >
        </button>
        <div id="trials">
          <button
            v-for="(id, i) in ['card-current-trial', 'card-previous-trial']"
            :id="id"
            :key="id"
            class="resume-link"
            :hidden="!trials[i] || trials[i].id === active?.id"
            :title="
              trials[i]
                ? trials[i].file + ' · ' + trialInfo(trials[i], game?.id === trials[i].id ? game : undefined)
                : undefined
            "
            :disabled="!!restoringTrial"
            @click="actions.trial(trials[i])"
          >
            <Icon :name="i ? 'swap' : 'board'" />
            <span
              ><strong>{{ t(i ? "trial.previous" : "trial.current") }}</strong
              ><small v-if="trials[i]">{{
                trialInfo(trials[i], game?.id === trials[i].id ? game : undefined)
              }}</small></span
            >
          </button>
        </div>
      </div>
    </section>
    <Teleport :to="game?.takeover ? '#trials' : '#formal'" defer>
      <button
        id="card-resume"
        :hidden="!active"
        :title="currentTrial ? currentTrial.file + ' · ' + label : undefined"
        @click="actions.resume"
      >
        <Icon name="board" />
        <span v-if="active" class="resume-copy">
          <strong>{{ t(active.takeover ? "menu.resume_trial" : "menu.resume") }}</strong
          ><span class="desk-turn">{{ turn(active) }}</span> <small>{{ label }}</small
          ><span class="resume-time">{{ clock || gameClocks(active) }}</span></span
        >
        <span class="save-cta">{{ t("menu.resume") }}</span>
      </button>
    </Teleport>
    <Teleport to="#welcome" :disabled="!welcome" defer>
      <section class="home-start">
        <h2>{{ t("menu.more") }}</h2>
        <UiButton id="card-new" @click="actions.start('ai')">
          <Icon name="board" /><span
            >{{ t("menu.card_ai") }}<small>{{ t("menu.card_ai_desc") }}</small></span
          >
        </UiButton>
        <UiButton id="card-pvp" @click="actions.start('pvp')">
          <Icon name="users" /><span
            >{{ t("menu.card_pvp") }}<small>{{ t("menu.card_pvp_desc") }}</small></span
          >
        </UiButton>
      </section>
    </Teleport>
    <section class="home-library">
      <div class="library-heading">
        <h2>{{ t("menu.recent") }}</h2>
        <UiButton id="card-storage" @click="isScreen('menu') && !model.library && showDialog(StorageDialog)">
          {{ t("space.title") }}
        </UiButton>
        <UiButton id="card-study" @click="isScreen('menu') && !model.library && showDialog(StudyDialog, { model, actions })">
          <Icon name="board" />{{ t("study.title") }}
        </UiButton>
        <RecordImport v-if="!model.library" screen="menu" button-id="home-import" file-id="home-file" icon />
        <UiButton id="card-records" @click="actions.page(0)">
          <Icon name="records" />{{ t("menu.card_review") }}
        </UiButton>
      </div>
      <div class="first-saved" v-if="finished">
        <span>{{ game ? t("menu.vs", game.names) : finished.file }}</span>
        <UiButton v-if="!game" @click="actions.saved(finished.file,false,finished.record_version)">{{ t("practice.review") }}</UiButton>
        <UiButton id="desk-first" @click="actions.saved(finished.file,true,finished.record_version)">{{ t("first.start") }}</UiButton>
      </div>
      <DuePractice v-if="isScreen('menu') && !model.library"
        @start="isScreen('menu') && !model.library && showDialog(StudyDialog, { model, actions, batch: true })" />
      <div id="home-recent">
        <Records :desk="model" v-if="model.recent" :result="model.recent" :page="0" recent :actions="actions" />
        <button v-else-if="game?.saved_file" @click="actions.saved(game.saved_file)">
          {{ t("menu.vs", game.names) }} · {{ t("practice.review") }}
        </button>
        <template v-else>{{ t("menu.blank") }}</template>
      </div>
    </section>
    <button id="library-clock" :hidden="!clock" @click="libraryActions.resume">
      {{ clock }}　{{ t("menu.resume") }}
    </button>
    <div class="panel menu-panel" id="menu-panel">
      <template v-if="model.library">
        <div v-if="model.error" class="sec" role="alert">{{ model.error }}</div>
        <Records :desk="model" :result="model.catalog ?? noRows" :pending="!model.catalog" :failed="!!model.error" :page="model.page" :actions="libraryActions" />
      </template>
      <EnginePanel v-else-if="model.status" :model="model" :actions="actions" :st="model.status" />
    </div>
    <div style="height: 12px"></div>
  </div>
</template>
