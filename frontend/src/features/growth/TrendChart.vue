<script setup lang="ts">
import { computed } from "vue";
import { t } from "../../i18n";
import type { Row } from "../review/recent";
const props=defineProps<{rows:Row[];selected:string}>();
const emit=defineEmits<{choose:[file:string]}>();
const top=computed(()=>Math.max(1,Math.ceil(Math.max(...props.rows.map(x=>x.loss)))));
const width=computed(()=>Math.max(520,props.rows.length*42+52));
const nodes=computed(()=>props.rows.slice().reverse().map((row,i)=>({
  x:40+(width.value-70)*(props.rows.length>1?i/(props.rows.length-1):.5),
  y:153-row.loss/top.value*127,row
})));
</script>
<template>
  <figure class="growth-plot">
    <figcaption>{{t("growth.axis")}}</figcaption>
    <div class="plot-scroll">
      <svg :viewBox="'0 0 '+width+' 192'" :style="{minWidth:Math.max(296,rows.length*34)+'px'}"
          role="group" :aria-label="t('growth.axis')">
        <g v-for="level in [0,.5,1]" :key="level">
          <line x1="35" :x2="width-14" :y1="153-level*127" :y2="153-level*127" stroke="#ccd8cc" stroke-dasharray="3 4"/>
          <text x="4" :y="158-level*127">{{ top*level }}</text>
        </g>
        <polyline :points="nodes.map(p=>p.x+','+p.y).join(' ')" fill="none" stroke="#28705c" stroke-width="2.4" />
        <g v-for="({x,y,row},i) in nodes" :key="row.record.file">
          <circle role="button" data-dialog-keys="point" tabindex="0" :aria-pressed="row.record.file===selected"
            :aria-label="row.record.date+' · '+row.record.file+' · '+row.loss.toFixed(2)"
            :cx="x" :cy="y" :r="row.record.file===selected?8:5"
            :fill="row.record.file===selected?'#a24922':'#215941'" stroke="white" stroke-width="2"
            @click="emit('choose',row.record.file)" @keydown.enter.stop.prevent="emit('choose',row.record.file)"
            @keydown.space.stop.prevent="emit('choose',row.record.file)">
            <title>{{row.record.date}} · {{row.record.file}} · {{row.loss.toFixed(2)}}</title>
          </circle>
          <text v-if="i===0 || i===nodes.length-1 || (i%3===0 && i<nodes.length-2)" :x="x" y="179" text-anchor="middle">{{ row.record.date.slice(5) }}</text>
        </g>
      </svg>
    </div>
  </figure>
</template>
<style>
.growth-plot { margin:15px 0 8px; padding:12px; background:#eff4ed; border-radius:12px }
.plot-scroll { overflow:auto; scrollbar-width:thin }
.growth-plot figcaption { font-size:14px; color:#215541; font-weight:650 }
.growth-plot svg { display:block; width:100%; font-size:13px; fill:#45564d; font-variant-numeric:tabular-nums }
.growth-plot circle { cursor:pointer }
.growth-plot circle:hover,.growth-plot circle:focus-visible { stroke:#ad6c24; outline:0; stroke-width:4 }
</style>
