<script setup lang="ts">
// The end of what a running job writes, as it writes it. The whole of it is on the run's page.
import { computed, ref } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import type { Log } from '../runs/shapes'

const props = defineProps<{ level: string; runId: string }>()
const LINES = 4
const LONG = 2000 // of a line: a bar of dots may go on for good
const written = ref('') // the end of it, as it was written
const note = ref('')
/** A line as a terminal has it: what a return went back over is gone, as in a progress bar. One at its
 * end stays: what comes next goes over it. */
function asItStands(line: string): string {
  const [text, back] = line.endsWith('\r') ? [line.slice(0, -1), '\r'] : [line, '']
  return text.slice(text.lastIndexOf('\r') + 1).slice(-LONG) + back
}
/** The last lines that say something, and the one that may go on. */
function endOf(text: string): string {
  const lines = text.split('\n').map(asItStands)
  const last = lines.pop() ?? ''
  return [...lines.filter((line) => line.trim()).slice(-LINES), last].join('\n')
}
const tail = computed(() => written.value.split('\n').map((line) => line.trimEnd()).filter(Boolean).slice(-LINES).join('\n'))
let end: number | null = null // where it goes on; null: its end is asked for
const { failure } = usePoll<Log>({
  ask: (signal) => get(inLevel(props.level, 'runs', props.runId, 'log'), { after: end }, signal),
  got: (part) => {
    if (end !== null && !part.live) return // it ended: what is kept of it is another text
    note.value = part.note ?? ''
    if (part.log) written.value = endOf(end === null ? part.log : written.value + part.log)
    end = part.live ? part.end ?? null : null
  },
  every: () => 2000,
  own: 'failure',
})
</script>

<template>
  <template v-if="tail">
    <pre class="day-tail" aria-label="The end of its log" role="log" aria-live="off">{{ visible(tail) }}</pre>
    <p v-if="failure" class="muted small">Its log can’t be read now: this is what it said before.</p>
  </template>
  <p v-else class="muted small">{{ failure ? 'Its log can’t be read now.' : visible(note) || 'It wrote nothing yet.' }}</p>
</template>
