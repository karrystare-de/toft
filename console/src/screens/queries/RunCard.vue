<script setup lang="ts">
// What a run of the query needs: a profile of its engine, and none when it is over the lakes, a value
// for each bind its SQL names, and how many rows come at a time.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { get, inLevel, type Issue } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { OVER_LAKES } from '../../editor/sqlwords'
import { labelOf, notActive } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import BindFields from './BindFields.vue'
import type { Sent } from './binds'
import { givenOf, pickedOf, remember, SIZES } from './given'
import type { Profile, Remembered } from './shapes'

const props = defineProps<{
  level: string
  /** The id of the query, which a rename leaves as it is. */
  query: string
  engine: string
  profiles: Profile[]
  binds: string[]
  /** What the button does: `Run`, `Run the edit`, `Run rev 2`. */
  does: string
  edited: boolean
  /** Waits until `binds` are those of the text that would run: an edited one is asked about once
   * its reader pauses. False when they can't be known. */
  ready: () => Promise<boolean>
  /** What its runs were given last, but for the values. */
  ran: Remembered | null
  /** What the server said of a value. */
  problems: { field: string; message: string; hint: string }[]
}>()
const emit = defineEmits<{ run: [given: { profile: string | null; size: number; binds: Sent[] }] }>()

const given = givenOf(props.level, props.query, props.ran)
const overLakes = computed(() => props.engine === OVER_LAKES)
const profile = computed(() => pickedOf(given, props.profiles))
/** Keep it with the query, for its next page. An archived tenant takes no change: this page has it. */
const keep = () => { if (!notActive(props.level)) void remember(props.level, props.query, props.binds) }
function pick(name: string): void {
  given.profile = name
  keep()
}
function setSize(rows: number): void {
  given.size = rows
  keep()
}
/** Why an archived tenant can't run it with the profile: a run only reads, and goes on there, but it
 * may need a runtime that nothing there makes. Elsewhere a run makes it. */
const refused = shallowRef<Issue | null>(null)
const asksOf = computed(() => (notActive(props.level) ? profile.value?.name ?? '' : ''))
usePoll({
  ask: async (signal) => (asksOf.value ? (await get<{ refused: Issue | null }>(inLevel(props.level, 'queries', 'ready'), { profile: asksOf.value }, signal)).refused : null),
  got: (answer) => { refused.value = answer },
  every: () => null,
  whenShown: true,
  key: () => asksOf.value,
})
/** Why it can't run now. */
const why = computed(() => {
  if (overLakes.value) return null
  if (!props.profiles.length) return `There is no profile on ${props.engine}`
  if (!profile.value) return 'Pick a profile first'
  return refused.value ? visible(`${refused.value.message} (${refused.value.hint})`) : null
})
const fields = useTemplateRef('fields')
async function run(): Promise<void> {
  if (!await props.ready()) return
  const binds = fields.value?.given()
  if (!binds || !(profile.value || overLakes.value)) return
  pick(profile.value?.name ?? '')
  emit('run', { profile: profile.value?.name ?? null, size: given.size, binds })
}
</script>

<template>
  <section class="card" aria-label="Run it">
    <div class="run-fields">
      <div v-if="overLakes" class="run-field"><span>Runs on</span><span class="runs-on">The lakes of {{ visible(labelOf(level)) }}</span></div>
      <label v-else class="run-field">
        <span>Profile</span>
        <select aria-label="Profile" :value="profile?.name ?? ''" :disabled="!profiles.length" @change="pick(($event.target as HTMLSelectElement).value)">
          <option v-if="profiles.length && !profile" value="" disabled>Pick one…</option>
          <option v-for="one in profiles" :key="one.name" :value="one.name">{{ visible(one.name) }}{{ one.environment ? ` (${visible(one.environment)})` : '' }}</option>
        </select>
      </label>
      <BindFields ref="fields" :level="level" :query="query" :engine="engine" :binds="binds" :problems="problems" @kind="keep" />
      <label class="run-field">
        <span>Rows at a time</span>
        <select :value="given.size" aria-label="Rows at a time" @change="setSize(Number(($event.target as HTMLSelectElement).value))"><option v-for="n in SIZES" :key="n" :value="n">{{ n }}</option></select>
      </label>
      <KeyButton act="doIt" look="main" :unavailable="why" @press="run">{{ does }}</KeyButton>
    </div>
    <p v-if="!profiles.length && !overLakes" class="small">
      No profile of this level is on {{ engine }}. Add one first: <TypedCommand :command="`--tenant ${level} vault add NAME --platform ${engine}`" />.
    </p>
    <p v-else-if="!profile && !overLakes" class="small"><b>It ran with {{ visible(given.profile) }} last, which is not offered here any more:</b> it was archived or renamed, or is of another platform now. Pick the one to run it with.</p>
    <p v-if="profile?.production" class="small"><b>This reads production.</b> It asks before each run.</p>
    <p v-if="profile && !profile.has_secret && engine !== 'sqlite'" class="small">
      {{ visible(profile.name) }} has no secret. If it needs one: <TypedCommand :command="`--tenant ${level} vault edit ${profile.name} --secret -`" />.
    </p>
    <p class="muted small">
      <template v-if="binds.length">The values reach only the {{ overLakes ? 'query' : 'database' }}, and stay on this page until you reload it: no run, error or log keeps them, but for a date word such as <code>@yesterday</code>, which the run keeps with the day it was. </template>
      <template v-if="edited">The text runs as it is, saved or not, and Runs and jobs keeps it with the run: put values in binds, which are not kept.</template>
      <template v-else>Only what reads runs: {{ overLakes ? 'toft' : 'the database' }} refuses the rest.</template>
    </p>
    <p v-if="given.failure" class="problem small">{{ given.failure.unsure ? 'This may be kept with the query or not' : 'This is not kept with the query' }}: <SaidWords :text="given.failure.message" />. <SaidWords :text="given.failure.hint ?? ''" /></p>
  </section>
</template>
