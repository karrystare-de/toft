<script setup lang="ts">
// Over a text that a search found: the words it was found by, how many places hold them, and the way from
// one to the next, until Esc. The places are lit in the text (`editor/lit.ts`).
import { computed } from 'vue'
import type { Lit } from '../editor/lit'
import { MOST } from '../found'
import { useKey } from '../keys'
import { wordsOf } from '../marks'
import { visible } from '../text'
import KeyButton from './KeyButton.vue'
import KeyHint from './KeyHint.vue'

const props = defineProps<{
  text: string
  /** Whether the place that the hit showed is there: else the text was changed since. */
  isThere: boolean
  lit: Lit
  /** Whether Esc is something else's now, as a preview's. */
  isUnder?: boolean
}>()
const emit = defineEmits<{ step: [by: 1 | -1]; close: [] }>()
const said = computed(() => {
  const { isThere, lit: { count, at } } = props
  const places = `${count === MOST ? 'the first ' : ''}${count.toLocaleString('en')} ${count === 1 ? 'place' : 'places'}`
  if (at !== null) return `${at.toLocaleString('en')} of ${places}`
  if (isThere) return count ? places : 'the places that it was found at were changed since'
  const [stand, none] = wordsOf(props.text).length === 1 ? ['this word stands', 'this word is not in the text now'] : ['these words stand', 'none of these words is in the text now']
  return `The line it was found by is not there any more, or was changed since: ${count ? `${stand} in ${places}` : none}`
})
const close = () => emit('close')
useKey(() => (props.isUnder ? undefined : 'cancel'), close, { does: () => 'Put them out', spare: true, aside: true })
</script>

<template>
  <div class="lit-bar row" role="group" aria-label="Found by">
    <span class="lit-text">Found by “{{ visible(text) }}”</span>
    <span class="small grow" role="status">{{ said }}</span>
    <KeyButton act="findBack" small :unavailable="lit.count ? null : 'There is no place to go to'" @press="emit('step', -1)">Previous match</KeyButton>
    <KeyButton act="findNext" small :unavailable="lit.count ? null : 'There is no place to go to'" @press="emit('step', 1)">Next match</KeyButton>
    <KeyButton alike small @press="close">Put them out <KeyHint keys="Escape" /></KeyButton>
  </div>
</template>
