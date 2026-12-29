<script setup lang="ts">
// A run's call made again, from the press of a button: at once when all of it was kept, else in
// a form for what history dropped. One with date words has a form too: the days they are stand there
// before it starts. To run it with something `changed` the form opens in any case, and nothing starts
// before its reader says so. What it deletes or replaces is asked about first.
import { computed, onMounted, shallowRef, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import FormBox from '../../components/FormBox.vue'
import ValueTable from '../../components/ValueTable.vue'
import { useOpener } from '../../keys'
import { tellFailure } from '../../notices'
import { visible } from '../../text'
import { type Begun, isDry, type Made, type Problem } from '../search/form'
import RunForm from '../search/RunForm.vue'
import { onceFor, sayRun, wasStarted } from './again'

const props = defineProps<{
  level: string
  runId: string
  changed?: boolean
  /** Called once history has the new run, also when this is gone by then. */
  went?: () => void
  /** For a page that shows itself what comes of the call. */
  takes?: (startedId: string) => void
}>()
const emit = defineEmits<{ done: [] }>()
useOpener()
const router = useRouter()
const at = ['runs', props.runId, 'rerun']
const once = onceFor(props.level, props.runId)

const form = shallowRef<Made | null>(null)
const title = computed(() => (props.changed ? `Change and run ${visible(form.value?.name ?? '')} again` : `Re-run ${visible(form.value?.name ?? '')}`))
const found = shallowRef<Problem[]>([])
const fields = useTemplateRef('fields')
/** What shows was typed here before: nothing that is said of what the run had is so then. */
const isKept = computed(() => !!fields.value?.isKept)
const inForm = shallowRef(false)
const asks = shallowRef<string[] | null>(null)
const more = shallowRef(false) // it was said yes to once, and is asked again

onMounted(async () => {
  try {
    form.value = await get<Made>(inLevel(props.level, ...at))
    if (props.changed || form.value.again.length) inForm.value = true
    else await start()
  } catch (error) {
    refused(error)
  }
})
/** Start it with what was kept: `confirmed`, what the owner said yes to. */
async function start(confirmed?: string[]): Promise<void> {
  asks.value = null
  try {
    const begun = await post<Begun>(inLevel(props.level, ...at), { params: {}, once, confirmed })
    found.value = begun.problems
    if (begun.problems.length || begun.days) inForm.value = true
    else if (begun.started) {
      emit('done')
      started(begun.started)
    }
    else {
      more.value = !!confirmed
      asks.value = begun.asks
    }
  } catch (error) {
    refused(error)
  }
}
function refused(error: unknown): void {
  tellFailure(failureOf(error))
  emit('done')
}
function started(id: string): void {
  wasStarted(props.level, props.runId)
  const dry = !inForm.value && isDry(form.value) // in the form it may have been made a real one
  const { went, takes } = props
  if (takes) return takes(id)
  void sayRun(props.level, id, form.value?.name ?? '', router, dry).then(() => went?.())
}
</script>

<template>
  <ConfirmBox v-if="form && asks" over danger :title="`Run ${visible(form.name)} again?`" keep="Don’t run it" :does="more ? 'Yes, run it' : 'Run it'" :by="more ? 'yes' : 'confirm'" @keep="emit('done')" @act="start(asks)">
    <span v-for="sentence in asks" :key="sentence">{{ visible(sentence) }}</span>
    <ValueTable v-if="Object.keys(form.values).length" :values="form.values" />
  </ConfirmBox>
  <FormBox v-else-if="form && inForm" :title="title" @cancel="emit('done')">
    <p class="muted">
      <template v-if="isKept">What you typed here before is filled in, and not what it ran with. Nothing starts before you run it.</template>
      <template v-else-if="changed">What it ran with is filled in: change what you like. Nothing starts before you run it.</template>
      <template v-else>The saved params are filled in.</template>{{ ' ' }}
      <template v-if="form.again.length">The record dropped what is marked below, so it is asked for again.</template>
      <template v-else-if="!changed && found.length">The operation takes something else now than it did then{{ isKept ? '.' : ': put right what is marked.' }}</template>
      <template v-else-if="!changed && !isKept">Its date words are the days they were in that run, as it says below.</template>
    </p>
    <RunForm ref="fields" :level="level" :form="form" :at="at" :way="changed ? 'changed' : 'as it was'" :found="found" :title="title" :starts="(id) => ({ came: true, after: () => started(id) })" in-box @cancel="emit('done')" />
  </FormBox>
</template>
