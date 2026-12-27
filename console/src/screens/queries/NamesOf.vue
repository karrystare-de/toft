<script setup lang="ts">
// Beside what a SQL box offers: how many names of its profile the tenant keeps and of when they are, a
// button to load them, and one to forget them. Nothing here is done by itself.
import { computed, nextTick, useTemplateRef, watch } from 'vue'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TimeOf from '../../components/TimeOf.vue'
import { notActive } from '../../levels'
import { visible } from '../../text'
import { number } from '../lakes/words'
import { type NamesHere, type Of, tablesOf } from './profilenames'
import { useUntil, type useYeses } from './yeses'

const props = defineProps<{
  level: string
  of: Of
  names: NamesHere
  yeses: Pick<ReturnType<typeof useYeses>, 'end' | 'until'>
  /** Whether a yes here is for the runs of the page too. */
  runs?: boolean
  /** Alt+C is something else's now: a cursor is open. */
  keyless?: boolean
  /** The last run named a table or a column that is not there. */
  missed?: boolean
}>()
const { kept, unread, failure, starting, loading, cancelling, runId, soFar, read, question, isPersonal, load, cancel, forget } = props.names
const name = computed(() => visible(props.of.name))
const fixed = computed(() => notActive(props.level))
const has = computed(() => kept.value?.state === 'kept' || kept.value?.state === 'elsewhere')
const acting = computed(() => (!loading.value ? 'loadNames' : props.keyless ? undefined : 'stopReading'))
/** Why the button takes no press now. */
const cannot = computed(() => {
  if (cancelling.value) return 'It is being cancelled'
  if (loading.value ? !runId.value : starting.value) return 'It is being started'
  return loading.value ? null : fixed.value
})
/** What a screen reader hears: that it reads them, and what came of it, but not each number on the way. */
const heard = computed(() => (cancelling.value ? 'It is being cancelled' : loading.value || starting.value ? `Reading the names of ${name.value}` : read.value))
const [loader, forgetter] = [useTemplateRef('loader'), useTemplateRef('forgetter')]
const isForgettable = computed(() => has.value && !loading.value)
// where the next press is, when the button with the focus goes
watch(isForgettable, async (is) => {
  if (is || !forgetter.value?.hasFocus()) return
  await nextTick()
  loader.value?.focus()
})
/** A yes to the names alone, which no other place of the page tells of. */
const openUntil = computed(() => (props.runs || !props.of.production ? null : props.yeses.until(props.of.name)))
const until = useUntil(() => question.value?.holds ?? null)
function refuse(): void {
  const on = question.value?.on ?? ''
  question.value = null
  void props.yeses.end(on).catch(() => undefined)
}
</script>

<template>
  <span class="hidden" role="status">{{ heard }}</span>
  <span v-if="isPersonal">Personal keeps no names of a database’s tables: a tenant does, for its own profiles.</span>
  <template v-else-if="kept">
    <span v-if="cancelling">It is being cancelled…</span>
    <span v-else-if="loading || starting">{{ has ? 'Reading them again' : `Reading the names of ${name}` }}{{ soFar === null ? '…' : `: ${number(soFar)} so far` }}</span>
    <span v-else-if="kept.state === 'elsewhere'"><b>{{ name }} points somewhere else</b> since the names of {{ tablesOf(kept.count) }} were read <TimeOf :at="kept.loaded_at ?? ''" />, so they are not offered.</span>
    <span v-else-if="has">Read <TimeOf :at="kept.loaded_at ?? ''" />.<template v-if="missed"> <b>The run found no such name:</b> it may be gone since.</template><template v-if="kept.left_out"> {{ kept.left_out === 1 ? '1 name is left out: it can’t be typed.' : `${number(kept.left_out)} names are left out: they can’t be typed.` }}</template><template v-else-if="!kept.count"> The profile’s login sees no table.</template></span>
    <span v-if="openUntil">Production, open for its names until <TimeOf :at="openUntil" />.</span>
    <!-- one button, so that it keeps the focus as it turns -->
    <KeyButton ref="loader" v-bind="acting ? { act: acting } : { alike: true as const }" small :unavailable="cannot" @press="loading ? cancel() : load()">{{ loading ? 'Cancel' : has ? 'Load them again' : 'Load the names' }}</KeyButton>
    <KeyButton v-if="isForgettable" ref="forgetter" alike small :unavailable="fixed" @press="forget">Forget them</KeyButton>
  </template>
  <span v-if="unread">The names of {{ name }} can’t be looked at now: <SaidWords :text="unread.message" /></span>
  <ErrorBox v-if="failure" class="names-failed" :issue="failure">{{ kept?.state === 'kept' ? 'The names from before are still offered.' : '' }}</ErrorBox>
  <ConfirmBox v-if="question" over danger :title="visible(question.said)" keep="Don’t read them" :does="question.table ? 'Read its columns' : 'Read the names'" @keep="refuse" @act="question.again()">
    <span v-if="question.table">It reads the names and types of the columns of {{ question.table }}, and no row.</span>
    <span v-else>It reads the names of the tables and views that its login sees, in batches that you can stop, and no row.</span>
    <span>After your yes, this page reads names of {{ visible(question.on) }}{{ runs ? ', and runs on it,' : '' }} without asking until <TimeOf :at="until" /> ({{ Math.round(question.holds / 60) }} minutes), or until you leave it.{{ runs ? '' : ' A run still asks each time.' }}</span>
  </ConfirmBox>
</template>
