<script setup lang="ts">
// That something was typed here and is not saved, while its form is closed: what has it, and
// Discard. And why it is not kept, when it isn't, or which of two texts goes on.
import { computed } from 'vue'
import type { Draft, Typing } from '../drafts'
import { visible } from '../text'
import KeptBox from './KeptBox.vue'
import KeptLine from './KeptLine.vue'
import KeyButton from './KeyButton.vue'

const props = defineProps<{
  draft: Draft
  /** The button that opens its form, as that says: `Edit`. None where no form takes it any more. */
  opens?: string
  /** Its form is open, and has the rest. */
  open?: boolean
  /** That form is a dialog, so the page has none of the keys. */
  alone?: boolean
  /** Why nothing of it can be changed here. */
  fixed?: string | null
}>()
/** It was thrown away with the button of this line, which is gone with it; `back`: an Undo has it again. */
const emit = defineEmits<{ gone: []; back: [] }>()
/** Why no form takes it; and the buttons for what can be done with it. */
defineSlots<{ default?: () => unknown; does?: () => unknown }>()
const LONGEST = 80 // characters of it that show
const wordsOf = ({ texts }: Typing) => Object.values(texts).flat().map((text) => text.trim()).filter(Boolean)
const begins = computed(() => {
  const [first = ''] = props.draft.text ? wordsOf(props.draft.text) : []
  const [line = ''] = first.split('\n')
  return line.length > LONGEST || line !== first ? `${line.slice(0, LONGEST)}…` : line
})
async function discard(): Promise<void> {
  if (await props.draft.discard(() => emit('back'))) emit('gone')
}
</script>

<template>
  <KeptBox v-if="draft.keeper" :keeper="draft.keeper" what="This" :name="draft.called()" :fixed="fixed" :among="!alone" @gone="emit('gone')">
    <template #default="{ text }"><p v-for="(one, at) in wordsOf(text)" :key="at" class="described">{{ visible(one) }}</p></template>
  </KeptBox>
  <div v-if="draft.keeper && draft.text && !open" class="row draft-line">
    <span class="grow">
      <b>What you typed for {{ draft.called() }} is not saved{{ begins ? ':' : '.' }}</b> <span v-if="begins">“{{ visible(begins) }}”</span> <span class="muted small"><KeptLine :state="draft.keeper.state" /> {{ fixed || !opens ? '' : `“${opens}” has it.` }}<slot /></span>
    </span>
    <slot name="does" />
    <KeyButton alike small :unavailable="fixed" @press="discard">Discard</KeyButton>
  </div>
</template>
