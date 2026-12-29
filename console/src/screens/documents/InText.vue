<script setup lang="ts">
// What of the library is in a document's text: the files it shows, and those that are pasted or
// dropped into it, while they are on their way. It comes with the first text that is opened.
import { watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import type { Known } from '../../editor/embeds'
import { many as counted, visible } from '../../text'
import { briefly } from '../library/shapes'
import { type Bringing, useBringing } from './bringing'
import { useEmbedded } from './embedded'
import type { Seen } from './printing'

const props = defineProps<{
  level: string
  /** The document's id. */
  id: string
  /** Why its text takes nothing. */
  fixed?: string | null
  sight: string[]
  draw: (known: Known) => void
  /** Where it keeps what the links show. */
  seen: Seen
  /** What came since it took the last. */
  given: readonly Bringing[]
}>()
const emit = defineEmits<{ took: [] }>()
useEmbedded({ level: () => props.level, id: () => props.id, sight: () => props.sight, draw: (known) => props.draw(known), seen: props.seen })
const { bring, now, stop } = useBringing(props.level, props.id, () => props.fixed)
watch(() => props.given, (given) => {
  if (!given.length) return
  emit('took')
  for (const one of given) void bring(one)
}, { immediate: true })
</script>

<template>
  <div class="adding-row" role="status">
    <p v-if="now" class="row adding-line">
      <span class="grow">Adding {{ briefly(visible(now.title)) }} to the library: {{ now.part }}%{{ now.waiting ? `. ${counted(now.waiting, 'more file')} ${now.waiting === 1 ? 'waits' : 'wait'}` : '' }}. The text shows it once it is there; leaving the page stops it.</span>
      <KeyButton alike small @press="stop">Stop</KeyButton>
    </p>
  </div>
</template>
