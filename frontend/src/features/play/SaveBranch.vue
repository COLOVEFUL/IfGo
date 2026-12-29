<script setup lang="ts">
import { ref, onBeforeUnmount } from "vue";
import UiButton from "../../ui/UiButton.vue";
import { closeDialog, toast } from "../../ui/dialog";
import { t, errText } from "../../i18n";
import { command } from "../../api";

const props = defineProps<{ revision:string; position:string }>();
const draft = ref("");
const error = ref("");
const busy = ref(false);
const life = new AbortController();
onBeforeUnmount(() => life.abort());
async function save() {
  if (!draft.value.trim() || busy.value || life.signal.aborted) return;
  busy.value = true;
  try {
    await command("/api/notebook/branch", { position_id:props.position, revision:props.revision, text:draft.value.trim() }, life.signal);
    if (!life.signal.aborted) { closeDialog(); toast(t("notes.saved")); }
  } catch(e) {
    if (!life.signal.aborted) error.value = errText(e);
  } finally { busy.value = false; }
}
</script>
<template>
  <h2>{{ t("notes.saveLine") }}</h2>
  <p>{{ t("notes.hint") }}</p>
  <textarea v-model="draft" class="branch-note" maxlength="240" rows="3" :aria-label="t('notes.text')" :placeholder="t('notes.text')" />
  <p v-if="error" role="alert">{{ error }}</p>
  <div class="actions">
    <UiButton id="dlg-cancel" @click="closeDialog">{{ t("study.cancel") }}</UiButton>
    <UiButton id="branch-save" variant="primary" :disabled="!draft.trim() || busy" @click="save">{{ t("notes.save") }}</UiButton>
  </div>
</template>
