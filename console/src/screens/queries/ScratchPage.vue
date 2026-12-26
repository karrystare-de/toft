<script setup lang="ts">
// The Scratch page, the first tab of screen 21: SQL that has no name. One box for each level, whose
// text is a draft that is there the next time; the statement at the cursor runs on a profile or over
// the lakes, and its rows stand below. It only reads, which the console says before it asks anything.
// A profile of production asks once, and then no more until the page is left or 30 minutes passed:
// the console holds that yes (`yeses.ts`).
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel, type Issue, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { attempt, changed, heard, hide, notice, show, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { changedSince, inPage } from '../../undos'
import BindFields from './BindFields.vue'
import { asJson, saidOf, type Sent as Bind } from './binds'
import { type Given, givenOf, holdValues, LAKES, remember, SIZES } from './given'
import { SCRATCH, scratchOf } from './keeper'
import KeptBox from './KeptBox.vue'
import LastTexts from './LastTexts.vue'
import OnWhat from './OnWhat.vue'
import { place, put } from './puts'
import QueriesHead from './QueriesHead.vue'
import ResultCard from './ResultCard.vue'
import { useRows } from './rows'
import SaveScratch from './SaveScratch.vue'
import { bindIn, type LastText, type Library, type OnWhat as On, type Profile, type Typed } from './shapes'
import { type Sent, useToRun } from './torun'
import { timeOf, useYeses } from './yeses'

const { level } = defineProps<{ level: string }>() // another one has a page of its own
const router = useRouter()
const levelName = visible(labelOf(level))
let here = true

// -- its text ---------------------------------------------------------------------------------

const keeper = scratchOf(level)
keeper.shows('the Scratch page')
const fixed = computed(() => notActive(level))
/** The text in an archived tenant, which keeps no draft: it is on this page alone. */
const own = ref<string | null>(null)
const text = computed({ get: () => own.value ?? keeper.state.text?.sql ?? '', set: write })
function write(sql: string): void {
  if (fixed.value) own.value = sql
  else keeper.typed({ sql }, !sql)
}
watch(fixed, (is) => {
  if (is || own.value === null) return
  const now = own.value
  own.value = null
  write(now)
})
const given = shallowRef<Given>() // once it is known what the runs before were given
const { failure: unread } = usePoll<{ typed: Typed }>({
  ask: (signal) => get(inLevel(level, 'queries', SCRATCH, 'typed'), {}, signal),
  got({ typed }) {
    given.value ??= givenOf(level, SCRATCH, typed.run)
    const was = keeper.seen(typed)
    if (!was) return
    const now = keeper.state.text
    heard(now ? 'The Scratch page was typed on elsewhere, and that text shows now' : 'The Scratch page was emptied elsewhere', inPage(level, () => keeper.back(was, now)))
  },
  every: () => 10_000,
  own: 'failure',
})
watch(unread, (is) => { if (is) given.value ??= givenOf(level, SCRATCH, null) }) // it can be typed on all the same
const kept = computed<[look: 'good' | 'busy' | 'bad', said: string]>(() => {
  const { phase, isPartly, keptAt } = keeper.state
  if (fixed.value) return ['bad', 'Not kept']
  if (phase === 'apart') return ['bad', 'Not kept']
  if (phase === 'failing') return ['bad', isPartly ? 'Not all of it is kept' : 'Not kept']
  if (phase !== 'kept') return ['busy', 'Typing…']
  return ['good', keptAt && text.value ? `Kept, ${startedAt(keptAt)}` : 'Kept as you type']
})

// -- what it runs on --------------------------------------------------------------------------

const page = shallowRef<On | null>(null)
/** Where it begins when nothing was picked before: the first profile that was not production's then. */
const first = ref('')
const on = computed(() => given.value?.profile || first.value)
const onLakes = computed(() => on.value === LAKES)
const profile = computed(() => page.value?.profiles.find(({ name }) => name === on.value))
const engine = computed(() => (onLakes.value ? 'duckdb' : profile.value?.engine ?? ''))
const { failure: unasked, now: look } = usePoll({
  async ask(signal) {
    const [asked, yes, at] = [on.value, yeses.idOf(on.value), inLevel(level, 'scratch')]
    return { asked, yes, answer: await (yes ? post<On>(at, { profile: asked, yes }, { signal }) : get<On>(at, {}, signal)) }
  },
  got({ asked, yes, answer }) {
    page.value = answer
    first.value ||= answer.profiles.find((one) => !one.production)?.name ?? LAKES
    if (yes) yeses.hears(asked, yes, answer.left_s)
  },
  every: () => 15_000,
  whenShown: true,
  own: 'failure',
})
const library = shallowRef<Library | null>(null)
const { now: count } = usePoll<Library>({
  ask: (signal) => get(inLevel(level, 'queries'), { limit: 1 }, signal),
  got: (answer) => { library.value = answer },
  every: () => null,
  whenShown: true,
})

/** Keep with the draft what the runs are given, but for the values. */
function keep(): void {
  if (!given.value) return
  given.value.profile ||= on.value
  if (!fixed.value) void remember(level, SCRATCH, binds.value)
}
function pick(name: string): void {
  if (!given.value) return
  given.value.profile = name
  failed.value = null
  keep()
}
function setSize(rows: number): void {
  if (!given.value) return
  given.value.size = rows
  keep()
}
const onBox = useTemplateRef('onBox')
useKey(() => 'runOn', () => onBox.value?.focus(), { does: () => 'To what it runs on' })

// -- the yes to production --------------------------------------------------------------------

let cursorWas = false // whether a cursor was open as the page was left
const { shown, start, next, end, whole } = useRows(() => level, () => { cursorWas = true })
let closed: typeof notice.value = null // what said last that the next run asks
function tellClosed(words: string): void {
  tell(words)
  closed = notice.value
}
const yeses = useYeses(level, (name, itsTime) => tellClosed(
  itsTime ? `30 minutes have passed: the next run on ${visible(name)} asks again` : `${visible(name)} was changed, or the console started anew: the next run on it asks again`,
), (open) => {
  const was = notice.value?.undo || notice.value?.failed ? notice.value : null
  if (!open.length && (!cursorWas || was)) return // what the notice before it says is worth more
  const both = (page: string, asks: string) => `You left ${page}: ${[cursorWas && 'its cursor was closed', open.length && asks].filter(Boolean).join(', and ')}.`
  // the names of a level are said in that level alone
  const said = (at: string | null) => (at === level
    ? both('the Scratch page', `${open.map(visible).join(' and ')} ask${open.length > 1 ? '' : 's'} again`)
    : both(`the Scratch page of ${levelName}`, 'production asks again there'))
  if (!was) return show({ text: said(level), on: (at) => ({ text: said(at) }) })
  show({ ...was, on(at) { // with its Undo
    const words = was.on?.(at) ?? was
    return { ...words, hint: [words.hint, said(at)].filter(Boolean).join(' ') }
  } })
})
const openUntil = computed(() => yeses.until(on.value))
async function askAgain(): Promise<void> {
  const name = on.value
  if (await attempt(() => yeses.end(name))) tellClosed(`The next run on ${visible(name)} asks again`)
}

// -- what would run ---------------------------------------------------------------------------

const sqlBox = useTemplateRef<InstanceType<typeof SqlEditor>>('sqlBox')
const results = useTemplateRef<InstanceType<typeof ResultCard>>('results')
const { hears, part, sql: toRun, sqlNow, refusal, calledNow, sure, take } = useToRun(() => sqlBox.value, () => text.value, () => text.value)
const called = computed(() => (!part.value || !sure.value ? 'the statement' : part.value.picked ? 'the picked text' : `statement ${part.value.no}`))
const large = (words: string) => `${words[0]?.toUpperCase()}${words.slice(1)}`
const isBlank = computed(() => !text.value.trim())

/** The binds of the statement on the profile, as the console reads them once it knows that the
 * statement only reads; and why it does not say them. One that is being typed on keeps those that it
 * had, and one that is refused has none of another's. */
const asked = shallowRef<{ of: string; no: string; binds: string[]; issue: Issue | null }>({ of: '', no: '', binds: [], issue: null })
const binds = computed(() => (onLakes.value || isBlank.value ? [] : asked.value.binds))
let pause: number | undefined
async function askBinds(): Promise<void> {
  clearTimeout(pause)
  const [sql, name] = [sqlNow() ?? '', profile.value?.name]
  const of = JSON.stringify([name, sql])
  const no = JSON.stringify([name, part.value?.no])
  if (!name || !sql.trim() || asked.value.of === of) return
  let answer
  try {
    answer = { of, no, binds: (await post<{ binds: string[] }>(inLevel(level, 'scratch', 'binds'), { profile: name, sql })).binds, issue: null }
  } catch (error) {
    answer = { of, no, binds: asked.value.no === no ? asked.value.binds : [], issue: failureOf(error) }
  }
  if (of === JSON.stringify([profile.value?.name, sqlNow()])) asked.value = answer
}
watch([toRun, () => profile.value?.name], () => {
  clearTimeout(pause)
  pause = window.setTimeout(() => void askBinds(), 300)
}, { immediate: true })

// -- a run ------------------------------------------------------------------------------------

/** What a run is of, as it was pressed. The question about production is answered later: what was
 * asked about is what runs, what stands over its rows and what "Save all rows" writes. */
interface Pressed extends Sent { sql: string; on: string; engine: string; called: string; size: number; binds: Bind[] }
const failed = shallowRef<Issue | null>(null)
const problems = shallowRef<{ field: string; message: string; hint: string }[]>([])
const asks = shallowRef<{ on: string; said: string; holds: number; again: () => void } | null>(null)
/** Whose rows show, on the profile as the console had it when they began: this page may not have
 * heard yet that it was changed. */
const running = shallowRef<Pressed & { profile: Profile | null } | null>(null)
const starting = ref(false)
const fields = useTemplateRef('fields')
const whyNot = computed(() => {
  if (!page.value || !given.value) return 'What there is to run on is being asked for'
  if (!onLakes.value && !profile.value) return 'Pick what it runs on first'
  return isBlank.value ? 'There is no statement to run' : null
})
const does = computed(() => (part.value && sure.value ? `Run ${called.value}` : 'Run'))

/** Take what runs now, when all of it is known; else say why not, where its reader is. */
async function press(): Promise<Pressed | null> {
  failed.value = refusal()
  problems.value = []
  if (failed.value) return null
  const [was, sql] = [on.value, sqlNow()]
  if (!onLakes.value) {
    if (asked.value.issue) asked.value = { ...asked.value, of: '' } // it may have been the console
    await askBinds()
    await nextTick() // each has a field
    if (!here) return null
    if (on.value !== was || sqlNow() !== sql) {
      failed.value = { code: 'TEXT_CHANGED', message: 'the page changed while the values it needs were asked for, and nothing ran', hint: 'Run it again: what shows now is what runs.' }
      return null
    }
    if (asked.value.issue) {
      failed.value = take().placed(asked.value.issue)
      return null
    }
  }
  const values = binds.value.length ? fields.value?.given() : []
  if (!values || sql === undefined || !given.value) return null
  keep()
  const sent = take()
  return { ...sent, sql, on: was, engine: engine.value, called: sent.called ?? 'the statement', size: given.value.size, binds: values }
}
/** One at a time: of two that were started at once nobody knows whose rows show. */
async function alone(work: () => Promise<void>): Promise<void> {
  if (starting.value) return
  starting.value = true
  try {
    await work()
  } finally {
    starting.value = false
  }
}
const run = () => alone(async () => {
  const now = await press()
  if (now) await begin(now)
})
/** `said`: its reader says yes to the question about it with this. */
async function begin(now: Pressed, said = false): Promise<void> {
  const { sql, size, placed } = now
  const lakes = now.on === LAKES
  failed.value = asks.value = null
  try {
    const begun = await start(['scratch', 'rows'], {
      sql, size, once: crypto.randomUUID(), profile: lakes ? null : now.on,
      ...(lakes ? {} : { binds: now.binds, yes: yeses.idOf(now.on), said }),
    }, ({ profile: its }) => {
      const from = lakes ? `the lakes of ${levelName}` : `${now.on}, ${its?.environment ?? 'no environment'}`
      return {
        from: `${from}, ${now.called}`, what: 'query', size, placed,
        all: lakes ? { operation: 'dataset.download', sent: { sql }, file: 'rows', sql, on: from } : {
          operation: 'db.download', sent: { profile: now.on, sql, ...(now.binds.length ? { binds: asJson(now.binds) } : {}) }, file: 'rows',
          sql, on: from, values: now.binds.map((one) => [bindIn(now.engine, one.name), saidOf(one)]),
        },
      }
    })
    if (!here) return
    const { profile: its = null } = begun
    if (its && page.value) page.value = { ...page.value, profiles: page.value.profiles.map((one) => (one.name === its.name ? its : one)) }
    problems.value = begun.problems
    if (!lakes && !begun.problems.length) yeses.takes(now.on, begun.yes) // a wrong value is told before any yes
    if (yeses.until(now.on) && closed && notice.value === closed) hide() // it is true no more
    if (begun.asks.length) asks.value = { on: now.on, said: begun.asks.join(' '), holds: begun.yes?.holds_s ?? 0, again: () => void alone(() => begin(now, true)) }
    else if (!begun.problems.length) running.value = { ...now, profile: its }
  } catch (error) {
    failed.value = placed(failureOf(error))
    // the console may have taken the yes before that: the band would say that the next run asks
    if (said) void yeses.end(now.on).catch(() => undefined)
  }
}
/** The question is answered with no: it can't be said yes to any more. */
function refuse(): void {
  const name = asks.value?.on ?? ''
  asks.value = null
  void yeses.end(name).catch(() => undefined) // it has no yes, whatever becomes of this
}
const clock = ref(Date.now()) // for until when a yes would hold, while its question stands
let ticks: number | undefined
watch(asks, (open) => {
  clearInterval(ticks)
  clock.value = Date.now()
  if (open) ticks = window.setInterval(() => { clock.value = Date.now() }, 5000)
})
/** Why it failed, as the text here has it. */
const why = shallowRef<Issue | null>(null)
watch(() => shown.value?.error, (error) => {
  why.value = error ? (shown.value?.ran.placed?.(error) ?? error) : null
  if (error) void look() // the profile may be another one now
})
const rows = computed(() => shown.value && { ...shown.value, error: why.value })
function toRows(): void {
  if (!results.value?.toRows()) tell('No rows to go to yet')
}
/** The operation that changes what a refused statement would: a lake's table has one. */
const changesIt = computed(() => (why.value?.code === 'READ_ONLY_SQL' && running.value?.on === LAKES ? 'dataset.write' : null))

// -- a name for it, and a text again ----------------------------------------------------------

const saving = shallowRef<{ sql: string; engine: string; called: string } | null>(null)
const whyNoName = computed(() => {
  if (fixed.value) return fixed.value
  if (onLakes.value) return 'A saved query runs on a profile, and not on lake tables'
  if (!profile.value) return 'Pick what it runs on first'
  if (isBlank.value) return 'There is no statement to save'
  return sure.value && (part.value?.many ?? 1) > 1 ? 'More than one statement is picked' : null
})
function nameIt(): void {
  failed.value = refusal() // of a very long text it is known only now
  if (!failed.value) saving.value = { sql: sqlNow() ?? '', engine: engine.value, called: large(calledNow() ?? 'the statement') }
}
function named(): void {
  saving.value = null
  void count()
}

async function putBack(one: LastText): Promise<void> {
  const was = text.value
  const { sql, at, isNew } = put(was, one.sql, engine.value)
  const its = one.profile ?? LAKES
  const about = its === LAKES ? 'the lakes' : visible(its)
  const offered = its === LAKES || page.value?.profiles.some(({ name }) => name === its)
  const elsewhere = its === on.value ? null : `It ran on ${about}${offered ? `, and the box is on ${onLakes.value ? 'the lakes' : visible(on.value) || 'nothing yet'}` : ', which is not offered here any more'}.`
  const more = { hint: elsewhere, act: elsewhere && offered ? { label: `Pick ${about}`, run: () => pick(its) } : undefined }
  if (isNew) {
    write(sql)
    changed('Put at the end of the box', inPage(level, async () => {
      if (text.value !== sql) throw changedSince('the Scratch page was typed on since')
      write(was)
    }), more)
  } else tell('It is in the box already: the cursor is at it', more)
  await nextTick()
  take() // what an earlier run says of its text later is of no word here
  if (sqlBox.value) place(sqlBox.value, sql, at)
}

const letValues = holdValues(level, SCRATCH)
onBeforeUnmount(() => {
  here = false
  clearTimeout(pause)
  clearInterval(ticks)
  letValues()
  keeper.leave()
})
</script>

<template>
  <section class="page">
    <QueriesHead :level="level" :library="library" :taken="!!keeper.state.other" />
    <ErrorBox v-if="unasked && !page" :issue="unasked">What a statement can run on is not known yet. It is asked for again.</ErrorBox>
    <ErrorBox v-if="unread" :issue="unread">What was typed here before can’t be read yet. It is asked for again.</ErrorBox>
    <KeptBox :keeper="keeper" what="The Scratch page" name="the Scratch page" :engine="engine" :fixed="fixed" @gone="sqlBox?.focus()" />
    <section v-if="given && page" class="card" aria-label="SQL">
      <div class="row">
        <label class="labelled">Run on
          <select ref="onBox" class="scratch-on" aria-label="Run on" :value="onLakes || profile ? on : ''" @change="pick(($event.target as HTMLSelectElement).value)">
            <option v-if="!onLakes && !profile" value="" disabled>Pick one…</option>
            <option v-for="one in page.profiles" :key="one.name" :value="one.name">{{ visible(one.name) }} ({{ one.engine }}{{ one.environment ? `, ${visible(one.environment)}` : '' }})</option>
            <option :value="LAKES">The lakes of {{ levelName }}</option>
          </select>
        </label>
        <KeyHint act="runOn" />
        <OnWhat v-if="onLakes || profile" :lakes="onLakes" :environment="profile?.environment ?? null" :production="profile?.production" />
        <label class="labelled">Rows at a time
          <select aria-label="Rows at a time" :value="given.size" @change="setSize(Number(($event.target as HTMLSelectElement).value))"><option v-for="n in SIZES" :key="n" :value="n">{{ n }}</option></select>
        </label>
        <span class="scratch-acts">
          <span class="save-line muted small" role="status" :title="keeper.state.keptAt ? wholeMoment(keeper.state.keptAt) : undefined"><span class="dot" :class="kept[0]" />{{ kept[1] }}</span>
          <KeyButton act="keepVersion" :unavailable="whyNoName" @press="nameIt">Save as query…</KeyButton>
          <KeyButton act="doIt" look="main" :unavailable="whyNot ?? (starting ? 'It is being started' : null)" @press="run">{{ does }}</KeyButton>
        </span>
      </div>
      <p v-if="!onLakes && !profile" class="small"><b>It ran on {{ visible(on) }} last, which is not offered here any more:</b> it was archived or renamed, or is no database now. Pick what to run on.</p>
      <div v-if="profile?.production" class="scratch-band" :class="{ 'is-open': openUntil }" role="status">
        <span class="grow">
          <template v-if="openUntil"><b>Production, open until {{ timeOf(openUntil) }}.</b> Runs on {{ visible(on) }} do not ask until then, or until you leave this page.</template>
          <template v-else><b>Production.</b> The next run asks first. After your yes this page does not ask again for 30 minutes.</template>
        </span>
        <KeyButton v-if="openUntil" act="askAgain" small @press="askAgain">Ask again from now on</KeyButton>
      </div>
      <SqlEditor ref="sqlBox" v-model="text" label="SQL of the Scratch page" :engine="engine" runs @chooses="hears" @to-rows="toRows" />
      <p v-if="fixed" class="small"><b>What you type is kept nowhere:</b> {{ fixed }}. It is on this page until you leave it, and can run.</p>
      <div v-if="binds.length" class="stack scratch-values">
        <b class="small">Values of {{ called }}</b>
        <div class="run-fields"><BindFields ref="fields" :level="level" :query="SCRATCH" :engine="engine" :binds="binds" :problems="problems" @kind="keep" /></div>
        <p class="muted small">The values reach only the database: no run, error or log keeps them. They stay in this page until you leave it.</p>
      </div>
    </section>
    <p v-else-if="!unasked" class="muted">Asking what there is to run on…</p>
    <ErrorBox v-if="failed" :issue="failed" />
    <template v-if="rows && running">
      <p class="scratch-ran" :title="visible(running.sql.slice(0, 2000))"><b class="small">{{ large(running.called) }} on {{ running.on === LAKES ? 'the lakes' : visible(running.on) }}</b> <OnWhat v-if="running.profile" :lakes="false" :environment="running.profile.environment" :production="running.profile.production" /> <span class="mono">{{ visible(running.sql.slice(0, 500).replace(/\s+/g, ' ').trim()) }}</span></p>
      <ResultCard ref="results" :level="level" name="the Scratch page" :now="rows" :whole="whole" @next="next" @end="end()" />
      <div v-if="changesIt" class="row"><KeyButton act="openForm" @press="router.push(pageIn(level, 'commands', changesIt))">Open the form of {{ changesIt }}</KeyButton></div>
    </template>
    <EmptyState v-if="given && page && isBlank && !rows" title="Nothing typed yet: the box above is ready">
      <span v-if="page.profiles.length">Type a SELECT and press Ctrl+Enter, for example <code>select count(*) from orders</code>. Several can stand in the box, each ended by a semicolon: the one at the cursor runs.</span>
      <span v-else>{{ levelName }} has no profile of a database yet, so only its lake tables can be asked. Add one with <TypedCommand :command="`--tenant ${level} vault add NAME --platform oracle`" />.</span>
      <span class="muted"><template v-if="!fixed">What you type is kept for {{ levelName }} until you take it out. </template>This page only reads, so nothing here can change data.</span>
    </EmptyState>
    <LastTexts :level="level" :after="`${shown?.runId ?? ''} ${shown?.state === 'ended'}`" @put="putBack" />
    <p class="muted small">This page only reads. Run history keeps the text of what ran, with passwords left out, and never a value or a row.</p>
    <SaveScratch v-if="saving" :level="level" v-bind="saving" @close="saving = null" @saved="named" />
    <ConfirmBox v-if="asks" over danger :title="visible(asks.said)" keep="Don’t run it" does="Run it on production" @keep="refuse" @act="asks.again()">
      <span>Only what reads can run, and its load is on the database that people work with.</span>
      <span>After your yes, this page runs on {{ visible(asks.on) }} without asking until {{ timeOf(clock + asks.holds * 1000) }} ({{ Math.round(asks.holds / 60) }} minutes), or until you leave it.</span>
    </ConfirmBox>
  </section>
</template>
