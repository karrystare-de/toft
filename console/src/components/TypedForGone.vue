<script setup lang="ts">
// What was typed for a thing that is gone, as after a restore of a backup that is older: no form has it
// any more, so its writer copies it.
import { copyText } from '../copy'
import { type Place, plain, useDraft } from '../drafts'
import { attempt, awayFrom, tell } from '../notices'
import KeyButton from './KeyButton.vue'

const props = defineProps<{ place: Place | null }>()
const draft = useDraft(() => props.place)
async function copy(): Promise<void> {
  const [{ place }, { text }, name] = [props, draft, draft.called()]
  if (place && text && await attempt(() => copyText(plain(text), 'it'))) tell(`Copied what you typed for ${name}.`, { on: awayFrom(place.level, 'what was typed was copied.') })
}
</script>

<template>
  <KeyButton v-if="draft.text" act="copyText" @press="copy">Copy what you typed</KeyButton>
</template>
