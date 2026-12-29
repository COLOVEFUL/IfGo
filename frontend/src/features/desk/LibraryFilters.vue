<script setup lang="ts">
import { t } from "../../i18n";
import UiButton from "../../ui/UiButton.vue";
import { search } from "./search";
defineEmits<{ apply:[reset:boolean] }>();
const outcomes=["B","W","draw","unknown"] as const;
const states=["done","none","running","queued","paused","error"] as const;
</script>

<template>
  <section class="record-filter">
    <UiButton id="lib-filter" variant="toggle" :pressed="search.expanded" :aria-expanded="search.expanded"
      @click="search.expanded=!search.expanded">{{ t("filter.title") }}{{ search.query ? " · ✓" : "" }}</UiButton>
    <UiButton v-if="search.query" id="lib-clear" @click="$emit('apply',true)">{{ t("filter.reset") }}</UiButton>
    <form v-if="search.expanded" @submit.prevent="$emit('apply',false)">
      <label>{{ t("filter.player") }}<input id="filter-player" v-model="search.draft.player" type="search" maxlength="120" /></label>
      <label>{{ t("filter.since") }}<input type="date" v-model="search.draft.since" :max="search.draft.until || undefined" /></label>
      <label>{{ t("filter.until") }}<input type="date" v-model="search.draft.until" :min="search.draft.since || undefined" /></label>
      <label>{{ t("board.size") }}<select id="filter-size" v-model="search.draft.size">
        <option value="">{{ t("filter.any") }}</option>
        <option v-for="n in 18" :value="String(n+1)" :key="n">{{ n+1 }}</option>
      </select></label>
      <label>{{ t("rec.result") }}<select id="filter-result" v-model="search.draft.winner">
        <option value="">{{ t("filter.any") }}</option>
        <option v-for="o in outcomes" :key="o" :value="o">{{ t(`filter.${o}`) }}</option>
      </select></label>
      <label>{{ t("library.status") }}<select id="filter-status" v-model="search.draft.analysis">
        <option value="">{{ t("filter.any") }}</option>
        <option v-for="o in states" :key="o" :value="o">{{ t(`filter.${o}`) }}</option>
      </select></label>
      <UiButton type="submit" variant="primary" id="filter-submit">{{ t("filter.search") }}</UiButton>
    </form>
  </section>
</template>
<style>
.record-filter { margin-block:12px; display:flex; flex-wrap:wrap; gap:8px }
.record-filter form { flex-basis:100%; display:flex; flex-wrap:wrap; align-items:end; gap:10px; background:var(--soft); border-radius:10px; padding:14px; min-width:0 }
.record-filter label { display:grid; gap:5px; min-width:0; flex:1 1 124px; font-size:13px; color:var(--ink-dim) }
.record-filter :is(input,select) { min-height:40px; width:100%; min-width:0; border:1px solid var(--panel-edge); border-radius:6px; background:white; color:var(--ink); font:inherit; padding:5px }
</style>
