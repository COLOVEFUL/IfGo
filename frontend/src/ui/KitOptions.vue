<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef } from "vue";
import UiButton from "./UiButton.vue";
import { t, type MsgKey } from "../i18n";
import { boards, pieces, presets, signals } from "../kit";
import { sfx } from "../audio";
import { defaultSounds, soundKinds, tones, type SoundChoices, type SoundKind, type Tone } from "../sound-options";
import Icon from "./Icon.vue";
const emit = defineEmits<{ apply: [choices: SoundChoices] }>();
const groups = { surface: boards, piece: pieces, signal: signals };
const text = (key: string) => t(("kit." + key) as MsgKey);
const layer = ref("preset");
const sounds = shallowRef(sfx.choices);
const unavailable = ref(false);

function stopPreview() {
  sfx.stopPreview();
  unavailable.value = false;
}
async function listen(kind?: SoundKind) {
  unavailable.value = false;
  if (!await sfx.preview(sounds.value, kind)) unavailable.value = true;
}
function select(kind: SoundKind, tone: Tone) {
  sounds.value = { ...sounds.value, [kind]: tone };
  void listen(kind);
}
function resetSounds() {
  stopPreview();
  sounds.value = defaultSounds;
}
onBeforeUnmount(stopPreview);
</script>

<template>
  <div class="kit-head">
    <h2 id="kit-title">{{ t("kit.settings") }}</h2>
    <UiButton variant="icon" data-cancel :aria-label="t('kit.cancel')"><Icon name="close" /></UiButton>
  </div>
  <div class="kit-body">
    <div class="kit-preview">
      <canvas id="kit-sample" width="840" height="840" :aria-label="t('kit.preview')"></canvas>
      <div class="kit-size">
        <button v-for="n in [9, 13, 19]" :key="n" :data-size="n">{{ t("board.lines", { n }) }}</button>
        <label><input type="checkbox" id="kit-gray" /> {{ t("kit.gray") }}</label>
      </div>
      <p>{{ t("kit.tip") }}</p>
    </div>
    <div class="kit-fields" :data-layer="layer">
      <div class="kit-tabs seg" role="group" :aria-label="t('kit.settings')">
        <UiButton
          v-for="key in ['preset', 'surface', 'piece', 'signal', 'sounds']"
          :key="key"
          variant="choice"
          :data-layer-choice="key"
          :pressed="key === layer"
          @click="layer = key; stopPreview()"
        >
          {{ text(key) }}
        </UiButton>
      </div>
      <section>
        <h3>{{ t("kit.preset") }}</h3>
        <div class="kit-options preset">
          <button v-for="(p, i) in presets" :key="i" :data-preset="i">
            <canvas width="268" height="122" aria-hidden="true"></canvas>{{ text(p.surface) }}
          </button>
        </div>
      </section>
      <section v-for="(list, kind) in groups" :key="kind">
        <h3>{{ text(kind) }}</h3>
        <div class="kit-options" :class="kind">
          <button v-for="v in list" :key="v" v-bind="{ ['data-' + kind]: v }">
            <canvas
              :width="kind === 'signal' ? 270 : 144"
              :height="kind === 'signal' ? 48 : 84"
              aria-hidden="true"
            ></canvas>
            {{ text(v) }}
          </button>
        </div>
      </section>
      <section class="kit-sounds">
        <div class="sound-head">
          <h3><Icon name="sound" />{{ t("kit.sounds") }}</h3>
          <UiButton
            id="kit-listen"
            :disabled="sounds.stone === 'off' && sounds.capture === 'off'"
            @click="listen()"
          >
            <Icon name="play" />{{ t("kit.listen") }}
          </UiButton>
        </div>
        <div v-for="kind in soundKinds" :key="kind" class="sound-row">
          <span :id="'label-' + kind">{{ text(kind) }}</span>
          <div class="sound-options" role="group" :aria-labelledby="'label-' + kind" :data-sound="kind">
            <UiButton
              v-for="tone in tones"
              :key="tone"
              variant="choice"
              :data-tone="tone"
              :pressed="sounds[kind] === tone"
              @click="select(kind, tone)"
            >
              {{ tone === "off" ? t("kit.off") : t(`kit.${kind}.${tone}`) }}
            </UiButton>
          </div>
        </div>
        <p v-if="unavailable" role="status">{{ t("kit.unavailable") }}</p>
      </section>
    </div>
  </div>
  <div class="kit-actions">
    <UiButton id="kit-reset" @click="resetSounds">{{ t("kit.reset") }}</UiButton>
    <UiButton data-cancel>{{ t("kit.cancel") }}</UiButton>
    <UiButton variant="primary" id="kit-apply" @click="emit('apply', sounds)">{{ t("kit.apply") }}</UiButton>
  </div>
</template>
