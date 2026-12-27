<script setup lang="ts">
import UiButton from "../../ui/UiButton.vue";
import { t } from "../../i18n";

import { ref } from "vue";
import { errText } from "../../i18n";
const saved = ref(false);
const pending = ref(false);
const problem = ref("");
const props = defineProps<{
  collect?: () => Promise<unknown>;
  before: string;
  details: string;
  source: string;
  rows: { name: string; point: string; delta: string | null; loss?: string }[];
}>();
async function save() {
  if (!props.collect || saved.value || pending.value) return;
  pending.value = true;
  problem.value = "";
  try {
    await props.collect();
    saved.value = true;
  } catch (e) {
    problem.value = errText(e);
  } finally {
    pending.value = false;
  }
}
</script>

<template>
  <h3>{{ t("practice.answer") }}</h3>
  <div class="compare-list">
    <p class="compare-before">{{ t("practice.before", { rate: before }) }}</p>
    <div v-for="row in rows" :key="row.name">
      <span>{{ row.name }}</span
      ><b>{{ row.point }}</b>
      <span
        v-if="row.delta"
        class="key-delta"
        :data-sign="row.delta.startsWith('+') ? 'gain' : row.delta.startsWith('−') ? 'loss' : 'flat'"
        >{{ t("practice.delta", { delta: row.delta }) }}</span
      >
      <em v-if="row.loss">{{ row.loss }}</em>
    </div>
  </div>
  <details>
    <summary>{{ t("practice.details") }}</summary>
    {{ details }}<br />{{ source }}
  </details>
  <div class="practice-actions">
    <UiButton data-line="played">{{ t("practice.played_line") }}</UiButton>
    <UiButton data-line="top">{{ t("practice.best_line") }}</UiButton>
  </div>
  <UiButton id="study-collect" v-if="collect" :disabled="saved || pending" @click="save">
    {{ t(saved ? "study.saved" : pending ? "study.wait" : "study.collect") }}
  </UiButton>
  <small v-if="problem" role="alert">{{problem}}</small>
  <div id="practice-steps" hidden></div>
  <UiButton id="practice-plain">{{ t("practice.solo") }}</UiButton>
  <UiButton id="practice-pair">{{ t("practice.dual") }}</UiButton>
  <div class="practice-actions">
    <UiButton id="practice-reset">{{ t("practice.reset") }}</UiButton>
    <UiButton variant="primary" id="practice-next">{{ t("practice.next") }}</UiButton>
  </div>
</template>
