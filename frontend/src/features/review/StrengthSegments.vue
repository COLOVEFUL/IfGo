<script setup lang="ts">
import { computed } from "vue";
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import type { Segment, Color } from "./performance";

const props = defineProps<{parts:Segment[]; index:number; side:Color}>();
const emit = defineEmits<{"update:index":[number]}>();
const label = (s:number) => t(s === 1 ? "stone.black" : "stone.white");
const visible = computed(() => props.parts.slice(0,4));
const current = computed(() => props.parts[props.index]);
function range(i:number) {
  return i ? t("strength.between",{from:props.parts[i].start,to:props.parts[i].end}) : t("strength.all");
}
</script>

<template>
  <section class="strength-summary">
    <div class="strength-row">
      <h3>{{ index ? t("strength.selected") : t("strength.moveStats") }}</h3>
      <small v-if="parts.length>1">{{ t("strength.distribution",{side:label(side)}) }}</small>
    </div>
    <div v-if="parts.length>1" class="strength-segments" role="group" :aria-label="t('strength.period')">
      <UiButton v-for="(part,i) in visible" :key="i" variant="choice" :pressed="index===i"
        :data-period="i" @click="emit('update:index',i)">
        <b>{{ range(i) }}</b>
        <span class="strength-track" aria-hidden="true">
          <i v-for="q in part.sides[side-1].questions" :key="q.n"
            :style="{left:((q.n-part.start+0.5)/(part.end-part.start+1))*100+'%'}"></i>
        </span>
        <span>{{ t("strength.problems",{n:part.sides[side-1].questions.length}) }}</span>
      </UiButton>
    </div>
    <select v-if="parts.length>4" class="field" id="strength-more" :aria-label="t('strength.more')"
      :value="index" @change="emit('update:index',Number(($event.target as HTMLSelectElement).value))">
      <option v-for="(_,i) in parts" :key="i" :value="i">{{ t("strength.more") }} · {{ range(i) }}</option>
    </select>
    <table v-if="current">
      <thead><tr><th>{{ range(index) }}</th>
        <th v-for="row in current.sides" :key="row.side" scope="col" :class="{chosen:row.side===side}">
          <i class="stone-ico" :class="row.side===1?'b':'w'"></i> {{ label(row.side) }}
        </th>
      </tr></thead>
      <tbody>
        <tr><th scope="row">{{ t("strength.count") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">{{ row.rated }} / {{ row.total }}</td></tr>
        <tr><th scope="row">{{ t("strength.rate") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">
            {{ row.rate === null ? "—" : row.rate.toFixed(1)+"%" }}
            <small v-if="row.rated" class="strength-hits">({{ row.hits }} / {{ row.rated }})</small>
          </td></tr>
        <tr><th scope="row">{{ t("strength.loss") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">{{ row.average === null ? "—" : t("strength.points",{p:row.average.toFixed(1)}) }}</td></tr>
        <tr><th scope="row">{{ t("strength.questions") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">{{ row.rated ? row.questions.length : "—" }}</td></tr>
      </tbody>
    </table>
    <small v-if="parts.length>1">{{ t("strength.denominator") }}</small>
  </section>
</template>
