<script setup lang="ts">
// How far the file is that is on its way into the library, and a way to stop it.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { humanSize } from '../../size'
import { visible } from '../../text'
import type { Queue } from './copying'
import { briefly, counted } from './shapes'

const props = defineProps<{
  queue: Queue
  /** Its page has the key for something else: Stop is reached with Tab. */
  alike?: boolean
}>()
const now = computed(() => props.queue.now.value)
const waiting = computed(() => props.queue.waiting.value.length)
const part = computed(() => {
  const { file, gone } = now.value ?? { file: { bytes: 0 }, gone: 0 }
  return file.bytes ? Math.floor((100 * gone) / file.bytes) : 0
})
</script>

<template>
  <section v-if="now && queue.long.value" class="card copying" aria-label="On its way into the library">
    <div class="row">
      <b>{{ now.file.move ? 'Moving' : 'Copying' }} {{ briefly(visible(now.file.title)) }}</b>
      <span class="muted">{{ humanSize(now.gone) }} of {{ humanSize(now.file.bytes) }} ({{ part }}%)</span>
      <span class="grow" />
      <KeyButton v-if="now.stop && alike" alike small @press="now?.stop?.()">Stop</KeyButton>
      <KeyButton v-else-if="now.stop" keys="Alt+S" small @press="now?.stop?.()">Stop</KeyButton>
    </div>
    <progress :value="part" max="100" :aria-label="`${part}% of ${visible(now.file.title)}`" />
    <span class="muted small">
      {{ waiting ? `${counted(waiting, 'more file')} ${waiting === 1 ? 'waits' : 'wait'} for it.` : '' }}
      {{ now.stop ? 'Keep this page of the browser open: it hands the file over, and a reload stops it.' : 'It goes on when you leave this page.' }}
    </span>
  </section>
</template>
