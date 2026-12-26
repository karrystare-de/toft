<script setup lang="ts">
// The end of what a running job writes, as it writes it. The whole of it is on the run's page.
import { ref } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import type { Log } from '../runs/shapes'

const props = defineProps<{ level: string; runId: string }>()
const LINES = 4
const tail = ref('')
const note = ref('')
const lastOf = (text: string) => text.trimEnd().split('\n').slice(-LINES).join('\n')
let end: number | null = null // where it goes on; null: its end is asked for
const { failure } = usePoll<Log>({
  ask: (signal) => get(inLevel(props.level, 'runs', props.runId, 'log'), { after: end }, signal),
  got: (part) => {
    if (end !== null && !part.live) return // it ended: what is kept of it is another text
    note.value = part.note ?? ''
    if (part.log) tail.value = lastOf(end === null ? part.log : `${tail.value}${tail.value && !open ? '\n' : ''}${part.log}`)
    if (part.log) open = !part.log.endsWith('\n')
    end = part.live ? part.end ?? null : null
  },
  every: () => 2000,
  own: 'failure',
})
let open = false // whether the last line may go on
</script>

<template>
  <template v-if="tail">
    <pre class="day-tail" aria-label="The end of its log" role="log" aria-live="off">{{ visible(tail) }}</pre>
    <p v-if="failure" class="muted small">Its log can’t be read now: this is what it said before.</p>
  </template>
  <p v-else class="muted small">{{ failure ? 'Its log can’t be read now.' : visible(note) || 'It wrote nothing yet.' }}</p>
</template>
