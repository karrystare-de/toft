<script setup lang="ts">
// A run's call made again, from the press of a button: at once when all of it was kept, else in
// a form for what history dropped. One with date words has a form too: the days they are stand there
// before it starts. What it deletes or replaces is asked about first.
import { onMounted, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import FormBox from '../../components/FormBox.vue'
import ValueTable from '../../components/ValueTable.vue'
import { tellFailure } from '../../notices'
import { visible } from '../../text'
import { type Begun, isDry, type Made, type Problem } from '../search/form'
import RunForm from '../search/RunForm.vue'
import { onceFor, sayRun, wasStarted } from './again'

const props = defineProps<{ level: string; runId: string }>()
const emit = defineEmits<{ done: [] }>()
const router = useRouter()
const at = ['runs', props.runId, 'rerun']
const once = onceFor(props.level, props.runId)

const form = shallowRef<Made | null>(null)
const found = shallowRef<Problem[]>([])
const inForm = shallowRef(false)
const asks = shallowRef<string[] | null>(null)
const more = shallowRef(false) // it was said yes to once, and is asked again

onMounted(async () => {
  try {
    form.value = await get<Made>(inLevel(props.level, ...at))
    if (form.value.again.length) inForm.value = true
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
    else if (begun.started) started(begun.started)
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
  void sayRun(props.level, id, form.value?.name ?? '', router, dry)
  emit('done')
}
</script>

<template>
  <ConfirmBox v-if="form && asks" over danger :title="`Run ${visible(form.name)} again?`" keep="Don’t run it" :does="more ? 'Yes, run it' : 'Run it'" :by="more ? 'yes' : 'confirm'" @keep="emit('done')" @act="start(asks)">
    <span v-for="sentence in asks" :key="sentence">{{ visible(sentence) }}</span>
    <ValueTable v-if="Object.keys(form.values).length" :values="form.values" />
  </ConfirmBox>
  <FormBox v-else-if="form && inForm" :title="`Re-run ${visible(form.name)}`" @cancel="emit('done')">
    <p class="muted">
      The saved params are filled in.
      <template v-if="form.again.length">The record dropped what is marked below, so it is asked for again.</template>
      <template v-else-if="!found.length">Its date words are the days they were in that run, as it says below.</template>
      <template v-else>The operation takes something else now than it did then: put right what is marked.</template>
    </p>
    <RunForm :level="level" :form="form" :at="at" :found="found" in-box @started="started" @cancel="emit('done')" />
  </FormBox>
</template>
