<script setup lang="ts">
// What a run of the query needs: a profile of its engine, a value for each bind its SQL names,
// and how many rows come at a time.
import { computed, ref, shallowRef, useId, watch } from 'vue'
import { get, inLevel, type Issue } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { notActive } from '../../levels'
import { plus } from '../../days'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { midnight } from '../../time'
import { type BindKind, isGiven, KINDS, NOT_GIVEN, sent, type Typed } from './binds'
import { fieldsFor, givenOf, remember, SIZES } from './given'
import { bindIn, type Profile, type Remembered } from './shapes'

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
const emit = defineEmits<{ run: [given: { profile: string; size: number; binds: ReturnType<typeof sent>[] }] }>()
const id = useId()

const given = givenOf(props.level, props.query, props.ran)
const typed = given.values
/** The profile that was picked, by hand or by the run before; the first one while none was. One that
 * is not offered any more has no other take its place: it may be of another database. */
const profile = computed(() => props.profiles.find(({ name }) => name === given.profile) ?? (given.profile ? undefined : props.profiles[0]))
watch(() => props.binds, (names) => fieldsFor(props.level, props.query, names), { immediate: true })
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
const tried = ref(false)
const problem = (name: string): Pick<Issue, 'message' | 'hint'> | undefined =>
  tried.value && !isGiven(typed[name] as Typed) ? NOT_GIVEN : props.problems.find(({ field }) => field === name)
function setKind(name: string, kind: string): void {
  const now = typed[name]
  if (!now) return
  now.kind = kind as BindKind
  if (kind === 'yes_no') now.value = 'true'
  else if (kind === 'date' && !/^\d{4}-\d\d-\d\d$/.test(now.value)) now.value = ''
  keep()
}
/** Today and the day before, on the reader's own calendar. */
const DAYS = [['Today', 0], ['Yesterday', -1]] as const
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
  if (!props.profiles.length) return `There is no profile on ${props.engine}`
  if (!profile.value) return 'Pick a profile first'
  return refused.value ? visible(`${refused.value.message} (${refused.value.hint})`) : null
})
async function run(): Promise<void> {
  if (!await props.ready()) return
  tried.value = true
  const missing = props.binds.find((name) => !isGiven(typed[name] as Typed))
  if (missing !== undefined) {
    document.getElementById(`${id}-${missing}`)?.focus()
    return
  }
  if (!profile.value) return
  pick(profile.value.name)
  emit('run', {
    profile: profile.value.name, size: given.size, binds: props.binds.map((name) => sent(name, typed[name] as Typed)),
  })
}
</script>

<template>
  <section class="card" aria-label="Run it">
    <div class="run-fields">
      <label class="run-field">
        <span>Profile</span>
        <select aria-label="Profile" :value="profile?.name ?? ''" :disabled="!profiles.length" @change="pick(($event.target as HTMLSelectElement).value)">
          <option v-if="profiles.length && !profile" value="" disabled>Pick one…</option>
          <option v-for="one in profiles" :key="one.name" :value="one.name">{{ visible(one.name) }}{{ one.environment ? ` (${visible(one.environment)})` : '' }}</option>
        </select>
      </label>
      <div v-for="name in binds" :key="name" class="run-field" :class="{ wrong: problem(name) }" role="group" :aria-label="bindIn(engine, name)">
        <label :for="`${id}-${name}`" class="mono">{{ bindIn(engine, name) }}</label>
        <span class="row tight">
          <select :value="typed[name]?.kind" :aria-label="`What ${bindIn(engine, name)} is`" @change="setKind(name, ($event.target as HTMLSelectElement).value)">
            <option v-for="[kind, label] in KINDS" :key="kind" :value="kind">{{ label }}</option>
          </select>
          <select v-if="typed[name]?.kind === 'yes_no'" :id="`${id}-${name}`" v-model="typed[name].value" form="nowhere">
            <option value="true">true</option><option value="false">false</option>
          </select>
          <input
            v-else-if="typed[name] && isGiven({ kind: typed[name].kind, value: '' }) === false" :id="`${id}-${name}`" v-model="typed[name].value"
            :type="typed[name].kind === 'date' ? 'date' : 'text'" autocomplete="one-time-code" form="nowhere" spellcheck="false"
            :aria-invalid="!!problem(name)" :aria-describedby="problem(name) ? `${id}-${name}-why` : undefined"
          >
          <template v-if="typed[name]?.kind === 'date'">
            <KeyButton v-for="[day, away] in DAYS" :key="day" alike small @press="typed[name].value = plus(midnight(), away)">{{ day }}</KeyButton>
          </template>
        </span>
        <span v-if="problem(name)" :id="`${id}-${name}-why`" class="problem"><SaidWords :text="problem(name)?.message ?? ''" />. <SaidWords :text="problem(name)?.hint ?? ''" /></span>
      </div>
      <label class="run-field">
        <span>Rows at a time</span>
        <select :value="given.size" aria-label="Rows at a time" @change="setSize(Number(($event.target as HTMLSelectElement).value))"><option v-for="n in SIZES" :key="n" :value="n">{{ n }}</option></select>
      </label>
      <KeyButton act="doIt" look="main" :unavailable="why" @press="run">{{ does }}</KeyButton>
    </div>
    <p v-if="!profiles.length" class="small">
      No profile of this level is on {{ engine }}. Add one first: <TypedCommand :command="`--tenant ${level} vault add NAME --platform ${engine}`" />.
    </p>
    <p v-else-if="!profile" class="small"><b>It ran with {{ visible(given.profile) }} last, which is not offered here any more:</b> it was archived or renamed, or is of another platform now. Pick the one to run it with.</p>
    <p v-if="profile?.production" class="small"><b>This reads production.</b> It asks before each run.</p>
    <p v-if="profile && !profile.has_secret && engine !== 'sqlite'" class="small">
      {{ visible(profile.name) }} has no secret. If it needs one: <TypedCommand :command="`--tenant ${level} vault edit ${profile.name} --secret -`" />.
    </p>
    <p class="muted small">
      <template v-if="binds.length">The values reach only the database, and stay on this page until you reload it: no run, error or log keeps them. </template>
      <template v-if="edited">The text runs as it is, saved or not, and Runs and jobs keeps it with the run: put values in binds, which are not kept.</template>
      <template v-else>Only what reads runs: the database refuses the rest.</template>
    </p>
    <p v-if="given.failure" class="problem small">This is not kept with the query: <SaidWords :text="given.failure.message" />. <SaidWords :text="given.failure.hint ?? ''" /></p>
  </section>
</template>
