<script setup lang="ts">
// The rows of a table, from a cursor that opens when its reader asks for them: a look at them is a
// run, and opening the page is none.
import { ref, shallowRef, watch } from 'vue'
import { failureOf, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { awayFrom, notice, tell } from '../../notices'
import { visible } from '../../text'
import ResultCard from '../queries/ResultCard.vue'
import { useRows } from '../queries/rows'

const props = defineProps<{
  level: string; name: string
  /** The table is not here any more: the rows that came stay. */
  gone: boolean
}>()
const SIZE = 50
const { shown, start, next, end, whole } = useRows(() => props.level, () => {
  // what the notice before it says, and its Undo, is worth more
  if (!notice.value?.undo && !notice.value?.failed) tell(`You left ${visible(props.name)}: its cursor was closed.`, { on: awayFrom(props.level, 'you left the rows of a table, so their cursor was closed.') })
})
watch(() => props.gone, (is) => { if (is) void end(true) })
const refused = shallowRef<Issue | null>(null)
const starting = ref(false)
async function read(): Promise<void> {
  if (starting.value) return
  starting.value = true
  refused.value = null
  try {
    await start(['lakes', 'table', props.name, 'rows'], { once: crypto.randomUUID() }, {
      from: props.name, what: 'table', size: SIZE,
      all: { operation: 'dataset.download', sent: { table: props.name }, file: props.name.replace(/^.*\./, '') },
    })
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    starting.value = false
  }
}
</script>

<template>
  <div class="stack">
    <div v-if="!gone" class="row">
      <span class="muted small grow">The first rows, as the table gives them: a table has no order of its own. Reading them is a run, which keeps none of them.</span>
      <KeyButton act="doIt" :look="shown ? 'plain' : 'main'" :unavailable="starting ? 'It is being started' : null" @press="read">{{ shown ? 'Read them again' : `Read the first ${SIZE} rows` }}</KeyButton>
    </div>
    <ErrorBox v-if="refused" :issue="refused" />
    <ResultCard v-if="shown" :level="level" :name="name" :now="shown" :whole="whole" @next="next" @end="end()" />
  </div>
</template>
