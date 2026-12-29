<script setup lang="ts">
import type { BodyOf, RecordDetail, VariationMove } from "../../types";
import type { KeyMove } from "../../key-moves";
import HumanPlay from "./HumanPlay.vue";
import LineInsights from "./LineInsights.vue";
import ShareButton from "./ShareButton.vue";
import SparDialog from "./SparDialog.vue";
import UiButton from "../../ui/UiButton.vue";
import { onBeforeUnmount, ref, shallowRef } from "vue";
import { t, errText } from "../../i18n";
import { studyTime, type Card } from "../study/schedule";
import { useStudyDirectory } from "../study/useStudyCatalog";
import { pointLabel, type Feedback } from "./feedback";
import ComparisonTable from "./ComparisonTable.vue";

const sparring = ref(false);
const exercise = ref<string>();
const saved = shallowRef<Card>();
const pending = ref(false);
const problem = ref("");
const life = new AbortController();
onBeforeUnmount(() => life.abort());
const { changed, refresh, readFailed } = useStudyDirectory(life.signal, (directory) => {
  if (!exercise.value) return;
  // 另一页可能已归档、切换有效版本、提前作答或删除。题目身份不随版本变化。
  saved.value = directory.cards.find((c) => c.exercise === exercise.value && c.active);
  if (!saved.value) {
    exercise.value = undefined;
    problem.value = t("study.removed");
  }
});
const props = defineProps<{
  spar?: { record:RecordDetail; item:KeyMove; request:BodyOf<"/api/review/practice">; first:VariationMove };
  beforeSpar: () => void;
  human?:Omit<BodyOf<"/api/review/alternative">,"reference">;
  previewHuman:(move?:VariationMove)=>void;
  evidence: {moves:VariationMove[];index:number;jump:(i:number)=>void;human:boolean};
  record:RecordDetail;
  n:number;
  collect?: () => Promise<Card>;
  feedback: Feedback;
  source: string;
}>();
async function save() {
  if (!props.collect || exercise.value || pending.value) return;
  pending.value = true;
  problem.value = "";
  try {
    const receipt = await props.collect();
    if (life.signal.aborted) return;
    exercise.value = receipt.exercise;
    await changed();
  } catch (e) {
    problem.value = errText(e);
  } finally {
    pending.value = false;
  }
}
</script>

<template>
  <h3>{{ t("practice.answer") }}</h3>
  <ComparisonTable :feedback="feedback" :source="source" />
  <div class="practice-actions">
    <UiButton
      v-if="feedback.mine && feedback.mine.point !== feedback.played.point && feedback.mine.point !== feedback.best.point"
      data-line="mine" class="practice-mine"
    >{{ t("practice.mine_line", { point: pointLabel(feedback.mine.point, feedback.size) }) }}</UiButton>
    <UiButton data-line="played">{{ t("practice.played_line") }}</UiButton>
    <UiButton data-line="top">{{ t("practice.best_line") }}</UiButton>
  </div>
  <LineInsights :feedback="feedback" :source="source" :line="evidence" :n="n" />
  <HumanPlay v-if="human" :request="human" :feedback="feedback" :visible="evidence.human" :preview="previewHuman"/>
  <ShareButton id="practice-share" :record="record" :n="n-1" :line="evidence.moves" />
  <UiButton id="spar-open" v-if="spar" @click="beforeSpar(); sparring=true">{{ t("spar.title") }}</UiButton>
  <SparDialog v-if="spar && sparring" v-bind="spar" @close="sparring=false" />
  <UiButton id="study-collect" v-if="collect" :disabled="!!exercise || pending" @click="save">
    {{
      exercise
        ? t("study.saved", { home: t("nav.desk"), library: t("study.title") })
        : t(pending ? "study.wait" : "study.collect")
    }}
  </UiButton>
  <div v-if="exercise && readFailed" class="study-error" role="alert">
    {{ t("study.read_failed") }}
    <UiButton id="study-reload-schedule" @click="refresh">{{ t("study.refresh") }}</UiButton>
  </div>
  <div v-else-if="saved" id="study-schedule" role="status">
    {{ saved.archived ? t("study.in_archive") : t("study.due_at", { date: studyTime(saved.due) }) }}
  </div>
  <small v-if="problem" role="alert">{{ problem }}</small>
  <div id="practice-steps" hidden></div>
  <UiButton id="practice-plain">{{ t("practice.solo") }}</UiButton>
  <UiButton id="practice-pair">{{ t("practice.dual") }}</UiButton>
  <div class="practice-actions">
    <UiButton id="practice-reset">{{ t("practice.reset") }}</UiButton>
    <UiButton variant="primary" id="practice-next">{{ t("practice.next") }}</UiButton>
  </div>
</template>
