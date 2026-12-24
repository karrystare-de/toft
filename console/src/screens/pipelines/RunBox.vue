<script setup lang="ts">
// The form of a run, or of a dry one, over the page: the variables of the revision that runs. What is
// typed stays in the page's memory for the next time, and run history keeps none of it.
import { computed, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { type Left, useLeft } from '../search/left'
import RunForm from '../search/RunForm.vue'
import FormCommand from '../tools/FormCommand.vue'
import { formOf, varsOf, wrongIn } from './given'
import type { Pipeline } from './shapes'

const props = defineProps<{
  level: string
  /** The pipeline as the page has it: at the revision to run, or at another one. */
  pipeline: Pipeline
  rev: number
  dry: boolean
  /** Whether a run of it goes on now. */
  going: boolean
}>()
const emit = defineEmits<{ started: [id: string, rev: number]; cancel: [] }>()
const asked = shallowRef<Pipeline | null>(null)
const pipeline = computed(() => (props.pipeline.rev === props.rev ? props.pipeline : asked.value))
const { failure } = usePoll<Pipeline | null>({
  ask: async (signal) => (pipeline.value ? asked.value : get(inLevel(props.level, 'pipelines', 'pipeline', props.pipeline.name), { rev: props.rev }, signal)),
  got: (answer) => { asked.value = answer },
  every: () => null,
  own: 'all',
})
const title = computed(() => `${props.dry ? 'Dry run' : 'Run'} ${visible(props.pipeline.name)}`)
const latest = computed(() => props.rev === props.pipeline.latest)
const usage = computed(() => `toft --tenant ${props.level} pipeline run ${props.pipeline.name}${latest.value ? '' : ` --rev ${props.rev}`}${props.dry ? ' --dry-run' : ''}`)
const form = computed(() => pipeline.value && formOf(pipeline.value, props.dry, usage.value))
const writes = computed(() => [...new Set(pipeline.value?.steps.flatMap(({ writes: table }) => table ?? []))])
const lead = computed(() => {
  const what = props.dry
    ? 'Runs every step on the first rows of each source, and writes nothing.'
    : writes.value.length ? `Writes ${writes.value.join(' and ')}.` : 'It has no step that writes a table.'
  return `Rev ${props.rev}${latest.value ? '' : `, not the latest (rev ${props.pipeline.latest})`}. ${what}`
})
// what is typed for a dry run is there for the run after it; the form tells of its own fields alone
const all = useLeft(props.level, ['pipelines', props.pipeline.name])
const names = computed(() => form.value?.fields.map(({ name }) => name) ?? [])
const ofForm = (own: boolean) => Object.fromEntries(Object.entries(all.now()).filter(([name]) => names.value.includes(name) === own))
const kept: Left = { now: () => ofForm(true), keep: (values) => all.keep({ ...all.now(), ...values }), drop: () => all.keep(ofForm(false)) }
const dryRun = () => (props.dry ? { dry_run: true } : {})
/** What runs is what the form says: the revision, and by its id the pipeline, whatever is saved or renamed meanwhile. */
const sends = (typed: Record<string, unknown>) =>
  ({ name: props.pipeline.name, id: props.pipeline.id, rev: String(props.rev), ...(pipeline.value ? varsOf(pipeline.value, typed) : {}), ...dryRun() })
const asCommand = (typed: Record<string, unknown>) =>
  ({ name: props.pipeline.name, ...(latest.value ? {} : { rev: String(props.rev) }), ...(pipeline.value ? varsOf(pipeline.value, typed) : {}), ...dryRun() })
</script>

<template>
  <FormBox :title="title" @cancel="emit('cancel')">
    <p class="muted">{{ visible(lead) }}</p>
    <p v-if="going && !dry" class="small" role="alert"><b>A run of it goes on now.</b> This one would write beside it.</p>
    <RunForm
      v-if="pipeline && form" :key="pipeline.rev" :level="level" :form="form" :at="['commands', 'pipeline.run', 'start']" :keeps="kept" :shown="names" :sends="sends"
      :checks="(typed) => (pipeline ? wrongIn(pipeline, typed) : [])" :act="dry ? 'Start the dry run' : 'Run'" in-box @started="emit('started', $event, rev)" @cancel="emit('cancel')"
    >
      <template #command="{ typed, show }">
        <p class="muted small">{{ form.fields.length ? 'A field left empty has the document’s own value. ' : '' }}Values are used and never recorded: neither run history nor a log has one.</p>
        <FormCommand :level="level" operation="pipeline.run" :usage="usage" :typed="() => asCommand(typed())" :show="show" />
      </template>
    </RunForm>
    <template v-else>
      <ErrorBox v-if="failure" :issue="failure" />
      <p v-else class="muted">Asking for its variables…</p>
      <div class="row end"><KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton></div>
    </template>
  </FormBox>
</template>
