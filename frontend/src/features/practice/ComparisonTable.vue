<script setup lang="ts">
import { computed } from "vue";
import { t } from "../../i18n";
import { rateText } from "../../domain/rates";
import { feedbackRows, type Feedback } from "./feedback";

const props = defineProps<{ feedback: Feedback; source: string }>();
const rows = computed(() => feedbackRows(props.feedback));
</script>

<template>
  <div class="compare-list">
    <p class="compare-before">
      {{ t(feedback.color === 1 ? "stone.black" : "stone.white") }} ·
      {{ t("practice.before", { rate: rateText(feedback.before, feedback.color) }) }}
    </p>
    <div class="compare-head">
      <span>{{ t("practice.move") }}</span>
      <span>{{ t("practice.rate_delta") }}</span>
      <span>{{ t("practice.loss_column") }}</span>
    </div>
    <div v-for="row in rows" :key="row.name" class="compare-row">
      <span>
        {{ row.name }}
        <b>{{ row.point }}</b>
      </span>
      <span
        v-if="row.delta"
        class="key-delta"
        :data-sign="row.delta.startsWith('+') ? 'gain' : row.delta.startsWith('−') ? 'loss' : 'flat'"
      >
        {{ row.delta }}
      </span>
      <span v-else>—</span>
      <span>{{ row.loss }}</span>
    </div>
  </div>
  <details class="compare-details">
    <summary>{{ t("practice.details") }}</summary>
    <p>{{ t("practice.basis") }}</p>
    <div v-for="row in rows" :key="row.name">{{ row.name }} {{ row.rate ?? "—" }}</div>
    {{ source }}
  </details>
</template>
