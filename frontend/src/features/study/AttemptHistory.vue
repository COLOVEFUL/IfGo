<script setup lang="ts">
import type { components } from "../../generated/api";
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import { pointLabel } from "../practice/feedback";
import { studyTime } from "./schedule";

type Wire = components["schemas"];
defineProps<{ result: Wire["Comparison"]; selected?: Wire["Attempt"]; busy: boolean; readonly: boolean }>();
const emit = defineEmits<{ retry: [attempt: Wire["Attempt"]] }>();
</script>

<template>
  <article v-for="a in result.history" :key="a.request_id" class="study-attempt">
    <small>{{ studyTime(a.at) }}</small>
    <b v-if="a.action !== 'reveal'">{{ pointLabel(a.point, result.card.size) }} ·</b>
    <template v-if="a.status === 'scored' && a.grade">
      {{ t(`hint.grade_${a.grade}`) }}
      <span v-if="a.loss != null && a.grade !== 'preferred'">
        {{ t("practice.loss", { x: a.loss.toFixed(1) }) }}
      </span>
      <small v-if="!a.advanced">{{ t("study.advanced_no") }}</small>
    </template>
    <template v-else-if="a.status !== 'scored'">{{ t(`study.${a.status}`) }}</template>
    <UiButton
      v-if="!readonly && a !== selected && (a.status === 'unscored' || a.status === 'interrupted')"
      :disabled="busy"
      @click="emit('retry', a)"
    >
      {{ t("study.retry") }}
    </UiButton>
  </article>
</template>
