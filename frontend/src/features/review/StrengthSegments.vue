<script setup lang="ts">
import { computed } from "vue";
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import type { KeyMove } from "../../key-moves";
import { critical, type Segment, type Color } from "./performance";

const props = defineProps<{parts:Segment[]; index:number; side:Color; phases:boolean; disabled:boolean}>();
const emit = defineEmits<{"update:index":[number]; mode:[boolean]; jump:[KeyMove]}>();
const label = (s:number) => t(s === 1 ? "stone.black" : "stone.white");
const visible = computed(() => props.parts.slice(0,4));
const current = computed(() => props.parts[props.index]);
const focused = computed(()=>current.value?.sides[props.side-1]);
const pct = (n:number,total:number) => total ? (100*n/total).toFixed(1)+"%" : "—";
function phase(i:number) {
  return t(i===1?"strength.open":i===2?"strength.middle":"strength.endgame");
}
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
    <div v-if="parts.length>1" class="strength-row strength-modes" role="group" :aria-label='t("strength.period")'>
      <UiButton variant="choice" :pressed="!phases" @click="emit('mode',false)">{{ t("strength.blocks") }}</UiButton>
      <UiButton variant="choice" :pressed="phases" id="strength-phases" @click="emit('mode',true)">{{ t("strength.phase") }}</UiButton>
    </div>
    <div v-if="parts.length>1" class="strength-segments" role="group" :aria-label="t('strength.period')">
      <UiButton v-for="(part,i) in visible" :key="i" variant="choice" :pressed="index===i"
        :data-period="i" @click="emit('update:index',i)">
        <b>{{ phases && i ? phase(i) : range(i) }}</b>
        <small v-if="phases && i">{{ range(i) }}</small>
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
        <tr data-quality="near"><th scope="row">{{ t("strength.near") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">
            {{ pct(row.quality?.near ?? 0,row.rated) }}
          </td></tr>
        <tr><th scope="row">{{ t("strength.loss") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">{{ row.average === null ? "—" : t("strength.points",{p:row.average.toFixed(1)}) }}</td></tr>
        <tr><th scope="row">{{ t("strength.questions") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">{{ row.rated ? row.questions.length : "—" }}</td></tr>
        <tr data-quality="win"><th scope="row">{{ t("strength.winCost") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">
            {{ row.quality ? t("strength.pp",{p:row.quality.win.toFixed(1)}) : "—" }}
          </td></tr>
        <tr data-quality="major"><th scope="row">{{ t("strength.major") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">
            {{ pct(row.quality?.severe ?? 0,row.rated) }}
          </td></tr>
        <tr data-quality="key"><th scope="row">{{ t("strength.keyRatio") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">
            <template v-if="row.quality?.critical">{{row.quality.handled}} / {{row.quality.critical}}</template>
            <template v-else>—</template>
          </td></tr>
        <tr data-quality="adjusted"><th scope="row">{{ t("strength.adjusted") }}</th>
          <td v-for="row in current.sides" :key="row.side" :class="{chosen:row.side===side}">
            <template v-if="row.quality">
              {{ t("strength.points",{p:row.quality.points.toFixed(1)}) }} ·
              {{ t("strength.pp",{p:row.quality.adjustedWin.toFixed(1)}) }}
              <small>{{t(row.quality.prior?"strength.adjustedBoth":"strength.adjustedOnly")}}</small>
            </template>
            <template v-else>—</template>
          </td></tr>
      </tbody>
    </table>
    <small v-if="focused && focused.total>focused.rated">{{ t("strength.skip",{n:focused.total-focused.rated}) }}</small>
    <details v-if="focused?.rated" class="strength-moves" :key="side+'-'+index+'-'+phases">
      <summary>{{t("strength.inspect",{side:label(side),n:focused.rated})}}</summary>
      <small>{{t("strength.inspectNote")}}</small>
      <div class="strength-steps">
        <UiButton v-for="move in focused.moves" :key="move.n" :disabled="disabled" :data-move="move.n" @click="emit('jump',move)">
          <b>{{t("strength.inspectMove",{n:move.n})}} {{critical(move)?"★":""}}</b>
          <span>{{t("strength.points",{p:move.result.pointLoss.toFixed(1)})}}</span>
          <span>{{t("strength.pp",{p:move.result.winLoss.toFixed(1)})}}</span>
        </UiButton>
      </div>
    </details>
    <small v-if="parts.length>1">{{ t("strength.denominator") }}</small>
  </section>
</template>
