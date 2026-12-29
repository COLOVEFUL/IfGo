<script setup lang="ts">
import { onBeforeUnmount, onMounted, useTemplateRef, watch } from "vue";
import { GoBoard } from "../../board";
import { replay } from "../../domain/replay";
import type { RecordDetail } from "../../types";
import type { KeyMove } from "../../key-moves";

const props = defineProps<{record:RecordDetail; question:KeyMove}>();
const canvas = useTemplateRef<HTMLCanvasElement>("canvas");
let board: GoBoard | undefined;
function draw() {
  if (!board) return;
  const {record, question} = props;
  const grid = new Int8Array(record.size ** 2);
  replay(grid, record, question.n - 1);
  board.setSize(record.size);
  board.setPosition(grid, null, question.color);
}
onMounted(() => {
  board = new GoBoard(canvas.value!);
  board.mode = "review";
  board.clickableColor = null;
  draw();
});
watch(() => props.question,draw);
onBeforeUnmount(() => board?.dispose());
</script>

<template>
  <div class="strength-board" aria-hidden="true"><canvas ref="canvas"></canvas></div>
</template>
