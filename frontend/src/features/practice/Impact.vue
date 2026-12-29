<script setup lang="ts">
import { t } from "../../i18n";
import { pointLabel, type Feedback } from "./feedback";
import { computed } from "vue";

const props = defineProps<{ feedback: Feedback; source?: string; status?: string }>();
const choice = computed(() => props.feedback.mine ?? props.feedback.played);
</script>

<template>
  <div class="practice-impact" role="status">
    <b>
      {{ t(feedback.mine ? "practice.mine" : "practice.actual") }}
      {{ pointLabel(choice.point, feedback.size) }}
    </b>
    <span>{{ t("practice.reference", { point: pointLabel(feedback.best.point, feedback.size) }) }}</span>
    <strong v-if="status" class="no-score">{{ status }}</strong>
    <strong v-else-if="choice.grade === 'preferred'">{{ t("practice.match") }}</strong>
    <strong v-else-if="choice.grade === 'good'">{{ t("practice.good") }}</strong>
    <strong v-else-if="choice.loss != null">{{ t("practice.fewer", { x: choice.loss.toFixed(1) }) }}</strong>
    <strong v-else class="no-score">{{ t("practice.no_score") }}</strong>
  </div>
  <div v-if="feedback.mine && feedback.played.loss != null" class="impact-played">
    {{ t("practice.actual") }} {{ pointLabel(feedback.played.point, feedback.size) }} ·
    {{ t("practice.loss", { x: feedback.played.loss.toFixed(1) }) }}
  </div>
  <div v-if="feedback.mine && !choice.grade && !status" id="practice-unscored" role="status">
    {{ t("practice.unavailable") }}
  </div>
  <p v-if="source">{{ source }}</p>
</template>
