<script setup lang="ts">
// What a run gave: that it is on its way, why it failed, or its rows so far, and whether there are
// more to ask for.
import { computed, onBeforeUnmount, ref, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import DataGrid from '../../components/DataGrid.vue'
import DayWords from '../../components/DayWords.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TimeOf from '../../components/TimeOf.vue'
import { followLost } from '../../focus'
import { pageIn } from '../../levels'
import { number, visible } from '../../text'
import { lasting } from '../../time'
import { KEPT, type Shown, type Whole } from './rows'
import SaveRows from './SaveRows.vue'

const props = defineProps<{ level: string; name: string; now: Shown; whole: Whole }>()
const emit = defineEmits<{ next: []; end: [] }>()
const router = useRouter()

const total = computed(() => props.now.before + props.now.rows.length)
const many = computed(() => `${number(total.value)} row${total.value === 1 ? '' : 's'}`)
const title = computed(() => {
  const { now } = props
  if (now.before) return `Rows ${number(now.before + 1)} to ${number(total.value)}`
  if (now.state === 'opening') return 'running'
  if (!now.at && now.state === 'ended') return now.how === 'failed' ? 'It failed' : now.how === 'cancelled' ? 'Cancelled' : 'Closed'
  if (now.how !== 'done') return total.value ? `The first ${many.value}` : 'No rows yet'
  if (!total.value) return 'No rows'
  return total.value === 1 ? 'The only row' : `All ${many.value}`
})
const isTable = computed(() => props.now.ran.what === 'table')
const redo = computed(() => (isTable.value ? 'Read them again' : 'Run it again'))
const again = computed(() => `${redo.value} to read on from the start.`)
const said = computed((): Record<string, string> => ({
  done: 'That was the last batch: the cursor is closed.',
  closed: `You closed the cursor. ${again.value}`,
  cancelled: `You cancelled a batch, and its cursor is closed. ${again.value}`,
  left: `The cursor closed when you left the page. ${again.value}`,
  restore: `The cursor closed, as a restore needs the level to itself. ${again.value}`,
  stopped: 'The console stopped, and closed the cursor.',
  failed: 'The rows above came before it failed: there may be more.',
}))
const foot = computed(() => {
  const { state, how, ran } = props.now
  if (state === 'open') return 'There are more. The cursor stays open while you are on this page, and closes when you leave.'
  if (state === 'reading') return `Reading the next ${ran.size} rows…`
  if (state === 'ended' && props.now.gone) return `Its ${ran.what} was not here any more, so its cursor was closed. The rows stay until you leave the page.`
  if (how === 'idle') return `Closed after ${lasting(props.now.idle)} without a look. ${again.value}`
  return said.value[how ?? ''] ?? 'Closing the cursor…'
})
/** Whether the first batch takes longer than a query on a runtime that is there. */
const slow = ref(false)
let timer: number | undefined
watch(() => props.now.state === 'opening', (opening) => {
  clearTimeout(timer)
  slow.value = false
  if (opening) timer = window.setTimeout(() => { slow.value = true }, 5000)
}, { immediate: true })
onBeforeUnmount(() => clearTimeout(timer))
// its buttons go with the cursor: who pressed one goes on among the rows
const box = useTemplateRef('box')
followLost(() => props.now.state, () => box.value?.querySelector<HTMLElement>('[role=grid]') ?? box.value)
/** Give the rows the focus; false when there are none. */
function toRows(): boolean {
  const grid = box.value?.querySelector<HTMLElement>('[role=grid]')
  grid?.focus()
  return !!grid
}
defineExpose({ toRows })
const openRun = () => router.push(pageIn(props.level, 'runs', props.now.runId ?? ''))
</script>

<template>
  <section ref="box" class="card" tabindex="-1" aria-label="Rows">
    <div class="row">
      <h2 aria-live="polite">{{ title }}</h2>
      <span class="muted small grow">
        <template v-if="now.state === 'opening'">Reading the first {{ now.ran.size }} rows from {{ visible(now.ran.from) }}.</template>
        <template v-else>from {{ visible(now.ran.from) }}<span v-if="now.at">, read <TimeOf :at="now.at" /></span><template v-if="now.read">: {{ visible(now.read) }}</template></template>
      </span>
      <KeyButton v-if="now.runId" act="openRun" @press="openRun">Open the run</KeyButton>
      <KeyButton v-if="now.state === 'opening'" act="stopReading" @press="emit('end')">Cancel</KeyButton>
    </div>
    <p v-if="now.dates.length" class="small"><DayWords :dates="now.dates" />.</p>
    <p v-if="now.unreached" class="problem" role="alert"><SaidWords :text="now.unreached.message" />: it is asked again. <SaidWords :text="now.unreached.hint ?? ''" /></p>
    <ErrorBox v-if="now.error" :issue="now.error" />
    <p v-if="slow && !isTable" class="muted small">The first run in a level also makes its runtime, which may take a minute.</p>
    <p v-if="!now.at && now.state === 'ended' && !now.error" class="muted">It read nothing. {{ redo }} to start over.</p>
    <template v-if="now.at">
      <p v-if="!now.rows.length && now.how === 'done'" class="muted">{{ isTable ? 'The table holds no rows.' : 'The query ran, and no row fits it.' }} Its columns:</p>
      <DataGrid :level="level" :label="`Rows of ${visible(name)}`" :columns="now.columns" :rows="now.rows" :before="now.before" :whole="whole" :more="now.state !== 'ended'" tools>
        <SaveRows :level="level" :name="name" :now="now" />
      </DataGrid>
      <p v-if="now.before" class="small"><b>The page keeps the last {{ number(KEPT) }} rows:</b> the first {{ number(now.before) }} are gone from it. {{ redo }} to see them.</p>
      <div class="row">
        <span class="muted small grow">{{ foot }}</span>
        <KeyButton v-if="now.state !== 'ended'" act="stopReading" @press="emit('end')">{{ now.state === 'open' ? 'Close the cursor' : 'Cancel' }}</KeyButton>
        <KeyButton v-if="now.state === 'open' || now.state === 'reading'" act="showMore" look="main" :unavailable="now.state === 'reading' ? 'They are on their way' : null" @press="emit('next')">Next {{ now.ran.size }} rows</KeyButton>
      </div>
    </template>
  </section>
</template>
