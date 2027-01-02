<script setup lang="ts">
// The form of a run, or of a dry one, over the page: the variables of the revision that runs. Which
// pipeline and which revision that is stands as it opens, whatever is saved, renamed or archived
// meanwhile. What is typed stays in the page's memory for the next time, and run history keeps none of it but a date word.
import { computed, ref, shallowRef } from 'vue'
import { Failure, get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOpener } from '../../keys'
import { usePoll } from '../../poll'
import { number, visible } from '../../text'
import type { Values } from '../search/form'
import { type Left, useLeft } from '../search/left'
import RunForm from '../search/RunForm.vue'
import type { Run as InHistory } from '../runs/shapes'
import FormCommand from '../tools/FormCommand.vue'
import { formOf, placed, varsOf, wrongIn } from './given'
import type { Pipeline } from './shapes'

const props = defineProps<{
  level: string
  /** The pipeline as the page has it now: at the revision to run, or at another one. */
  pipeline: Pipeline
  /** The revision to run, as the form opens. */
  rev: number
  dry: boolean
  /** The run whose rows broke a rule, for a dry run that is to show them; it `read` so many rows of
   * a source, 0: nobody knows how many. */
  seeks: string | null
  read: number
  /** Whether a run of it goes on now. */
  going: boolean
}>()
const emit = defineEmits<{ started: [id: string, rev: number]; cancel: [] }>()
useOpener()
const SOON = 5000 // ms, until it is asked again for what could not be read
const opened = props.pipeline
const { id, name, latest: was } = opened
const wanted = ref(props.rev)
/** What runs: the pipeline at the revision that the form says. */
const pipeline = shallowRef<Pipeline | null>(opened.rev === props.rev ? opened : null)
const { failure, now: ask } = usePoll<Pipeline | null>({
  ask: async (signal) => {
    if (pipeline.value?.rev === wanted.value) return null
    const found = await get<Pipeline>(inLevel(props.level, 'pipelines', 'pipeline', name), { rev: wanted.value }, signal)
    if (found.id === id) return found
    throw new Failure({ code: 'PIPELINE_RENAMED', message: `another pipeline is called \`${name}\` by now`, hint: 'Look for this one in the list of pipelines, by the name it has now.', level: props.level })
  },
  got: (found) => { pipeline.value = found ?? pipeline.value },
  every: () => null,
  key: () => wanted.value,
  own: 'all',
})
/** The day which that run's date words counted from: another day's rows may break no rule. History
 * has none of a run without a date word; undefined: it is not known yet. */
const day = ref<string | null | undefined>(props.seeks ? undefined : null)
const { failure: noDay } = usePoll<InHistory | null>({
  ask: async (signal) => (props.seeks && day.value === undefined ? get<InHistory>(inLevel(props.level, 'runs', props.seeks), {}, signal) : null),
  got: (said) => { if (said) day.value = typeof said.params?.today === 'string' ? said.params.today : null },
  every: () => (day.value === undefined ? SOON : null),
  own: 'all',
})
const rev = computed(() => pipeline.value?.rev ?? props.rev)
const title = computed(() => `${props.dry ? 'Dry run' : 'Run'} ${visible(name)}`)
/** The latest revision by now, but of another pipeline that has the name. */
const latest = computed(() => (props.pipeline.id === id ? props.pipeline.latest : was))
const isLatest = computed(() => rev.value === latest.value)
const isNew = computed(() => !isLatest.value && latest.value !== was)
/** Take the revision that was saved meanwhile: what is typed stays, for each variable that it has too. */
function take(): void {
  if (wanted.value === latest.value) void ask()
  else wanted.value = latest.value
}
const usage = computed(() => `toft --tenant ${props.level} pipeline run ${name}${isLatest.value ? '' : ` --rev ${rev.value}`}${props.dry ? ' --dry-run' : ''}`)
const form = computed(() => pipeline.value && formOf(pipeline.value, props.dry, usage.value))
const writes = computed(() => [...new Set(pipeline.value?.steps.flatMap(({ writes: table }) => table ?? []))])
const lead = computed(() => {
  const what = props.dry
    ? 'Runs every step on the first rows of each source, and writes nothing.'
    : writes.value.length ? `Writes ${writes.value.join(' and ')}.` : 'It has no step that writes a table.'
  return `Rev ${rev.value}${isLatest.value ? '' : `, not the latest (rev ${latest.value})`}. ${what}`
})
// what is typed for a dry run is there for the run after it; the form tells of its own fields alone
const all = useLeft(props.level, ['pipelines', id])
const names = computed(() => form.value?.fields.map(({ name }) => name) ?? [])
const ofForm = (own: boolean) => Object.fromEntries(Object.entries(all.now()).filter(([name]) => names.value.includes(name) === own))
/** What the form fills in by itself: it is none of what was typed, so it is not there the next time. */
const filled = computed((): Values => (props.seeks && props.read ? { rows: String(props.read) } : {}))
const typedOnly = (values: Values) => Object.fromEntries(Object.entries(values).filter(([name, value]) => filled.value[name] !== value))
const kept: Left = {
  at: all.at,
  now: () => Object.fromEntries(Object.entries(ofForm(true)).filter(([name]) => !(name in filled.value))),
  keep: (values) => all.keep({ ...all.now(), ...typedOnly(values) }),
  drop: () => all.keep(ofForm(false)),
  sent: all.sent,
}
const starts = (id: string) => { emit('started', id, rev.value); return { came: true } }
const dryRun = () => ({ ...(day.value ? { today: day.value } : {}), ...(props.dry ? { dry_run: true } : {}) })
/** By its id the server refuses to run another pipeline that has the name by now. The latest revision is
 * said as the one that its reader saw (`seen`): that one runs, and once it was mended the next is the same call. */
const sends = (typed: Record<string, unknown>) =>
  ({ name, id, [isLatest.value ? 'seen' : 'rev']: String(rev.value), ...(pipeline.value ? varsOf(pipeline.value, typed) : {}), ...dryRun() })
const asCommand = (typed: Record<string, unknown>) =>
  ({ name, ...(isLatest.value ? {} : { rev: String(rev.value) }), ...(pipeline.value ? varsOf(pipeline.value, typed) : {}), ...dryRun() })
</script>

<template>
  <FormBox :title="title" @cancel="emit('cancel')">
    <p class="muted">{{ visible(lead) }}</p>
    <div v-if="isNew && pipeline" class="row small" role="status">
      <span><b>Rev {{ latest }} was saved meanwhile.</b> This form runs rev {{ rev }}, as it said.</span>
      <KeyButton act="newest" small :unavailable="wanted === latest && !failure ? 'It is on its way' : null" @press="take">Take rev {{ latest }}</KeyButton>
    </div>
    <ErrorBox v-if="failure && pipeline" :issue="failure"><KeyButton v-if="failure.passing" act="tryAgain" small @press="ask">Try again</KeyButton></ErrorBox>
    <p v-if="seeks" class="small">
      <template v-if="read"><code>rows</code> has {{ number(read) }}, as many as that run read of a source. Only the first rows are read, so it may still miss those that broke the rule.</template>
      <template v-else>Only the first rows are read, so it may miss those that broke the rule: a larger <code>rows</code> reads more.</template>
    </p>
    <p v-if="going && !dry" class="small" role="alert"><b>A run of it goes on now.</b> This one would write beside it.</p>
    <RunForm
      v-if="pipeline && form && day !== undefined" :level="level" :form="form" :at="['commands', 'pipeline.run', 'start']" :keeps="kept" :filled="filled" :shown="names" :sends="sends"
      :wrong-in="(typed) => (pipeline ? wrongIn(pipeline, typed) : [])" :placed="placed" :does="dry ? 'Start the dry run' : 'Run'" in-box :title="title" :starts="starts" @cancel="emit('cancel')"
    >
      <template #command="{ typed, show }">
        <p class="muted small">{{ form.fields.length ? 'A field left empty has the document’s own value. ' : '' }}Values are used and never recorded: neither run history nor a log has one, but for a date word and its day.</p>
        <FormCommand :level="level" operation="pipeline.run" :usage="usage" :typed="() => asCommand(typed())" :show="show" :wrong="() => (pipeline ? wrongIn(pipeline, typed(), false) : [])" />
      </template>
    </RunForm>
    <template v-else>
      <ErrorBox v-if="failure" :issue="failure"><KeyButton v-if="failure.passing" act="tryAgain" small @press="ask">Try again</KeyButton></ErrorBox>
      <ErrorBox v-else-if="noDay" :issue="noDay" />
      <p v-else class="muted">Asking for its variables…</p>
      <div class="row end"><KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton></div>
    </template>
  </FormBox>
</template>
