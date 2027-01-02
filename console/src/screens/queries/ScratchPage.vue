<script setup lang="ts">
// The Scratch page, the first tab of screen 21: SQL that has no name. One box for each level, whose
// text is a draft that is there the next time; the statement at the cursor runs on a profile or over
// the lakes, and its rows stand below. It only reads, which the console says before it asks anything.
// A profile of production asks once, and then no more until the page is left or 30 minutes passed:
// the console holds that yes (`yeses.ts`).
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { get, inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeptBox from '../../components/KeptBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import SavedLine from '../../components/SavedLine.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import TimeOf from '../../components/TimeOf.vue'
import type { Known } from '../../editor/names'
import { OVER_LAKES } from '../../editor/sqlwords'
import TypedCommand from '../../components/TypedCommand.vue'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { attempt, awayFrom, changed, heard, hide, nextAct, type Notice, notice, show, tell, wordsBy } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { changedSince, inPage } from '../../undos'
import BindFields from './BindFields.vue'
import type { Sent as Bind } from './binds'
import { type Carried, carriedTo } from './carried'
import { type Given, givenOf, holdValues, LAKES, namesGiven, remember, SIZES } from './given'
import { keptSaid, SCRATCH, scratchOf } from './keeper'
import { useLakeNames } from './lakenames'
import { NO_SUCH, useLastColumns } from './lastcolumns'
import LastTexts from './LastTexts.vue'
import OnWhat from './OnWhat.vue'
import NamesOf from './NamesOf.vue'
import { useProfileNames } from './profilenames'
import { onlyOf, place, put } from './puts'
import QueriesHead from './QueriesHead.vue'
import ResultCard from './ResultCard.vue'
import { everyRow, useRun } from './run'
import SaveScratch from './SaveScratch.vue'
import type { LastText, Library, OnWhat as On, Profile, Typed } from './shapes'
import { type Sent, useToRun } from './torun'
import { useUntil, useYeses } from './yeses'

const { level } = defineProps<{ level: string }>() // another one has a page of its own
const router = useRouter()
const levelName = visible(labelOf(level))

// -- its text ---------------------------------------------------------------------------------

const keeper = scratchOf(level)
keeper.shows('the Scratch page')
const fixed = computed(() => notActive(level))
/** The text in an archived tenant, which keeps no draft: it is on this page alone. */
const unkept = ref<string | null>(null)
const text = computed({ get: () => unkept.value ?? keeper.state.text?.sql ?? '', set: write })
function write(sql: string): void {
  if (fixed.value) unkept.value = sql
  else keeper.typed({ sql }, !sql)
}
watch(fixed, (is) => {
  if (is || unkept.value === null) return
  const now = unkept.value
  unkept.value = null
  write(now)
})
const given = shallowRef<Given>() // once it is known what the runs before were given
const isRead = ref(false) // whether it is known what was typed here before
const { failure: unread } = usePoll<{ typed: Typed }>({
  ask: (signal) => get(inLevel(level, 'queries', SCRATCH, 'typed'), {}, signal),
  got({ typed }) {
    given.value ??= givenOf(level, SCRATCH, typed.run)
    const was = keeper.seen(typed)
    isRead.value = true
    if (!was) return
    const now = keeper.state.text
    heard(now ? 'The Scratch page was typed on elsewhere, and that text shows now' : 'The Scratch page was emptied elsewhere', level, () => keeper.back(was, now))
  },
  every: () => 10_000,
  own: 'failure',
})
watch(unread, (is) => { if (is) given.value ??= givenOf(level, SCRATCH, null) }) // it can be typed on all the same
const kept = computed(() => keptSaid(keeper.state, !!fixed.value, !!text.value))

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
useKey(() => 'runOn', () => onBox.value?.focus(), { does: () => 'To what it runs on', enabled: () => !!onBox.value })

// -- the yes to production --------------------------------------------------------------------

let cursorWas = false // whether a cursor was open as the page was left: it is told of before the yeses are
/** The console says the binds of the statement on the profile once it knows that the statement only
 * reads. One that is being typed on keeps those that it had; one that is refused has none of another's. */
const { shown, live, next, end, whole, failed, problems, asks, starting, known, askSoon, ready, alone, send } = useRun(() => level, () => { cursorWas = true }, () => {
  const [sql, name] = [sqlNow() ?? '', onLakes.value ? null : profile.value?.name]
  return name !== undefined && sql.trim() ? { at: inLevel(level, 'scratch', 'binds'), body: { profile: name, sql }, which: `${on.value} ${part.value?.no}`, none: [] } : null
})
let closed: typeof notice.value = null // what said last that the next run asks
function tellClosed(words: string): void {
  tell(words, { on: awayFrom(level, 'before the next run on a production profile toft asks again.') })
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
  if (!was) return show({ text: said(level), on: wordsBy(level, (at) => ({ text: said(at) })) })
  show({ ...was, on: wordsBy(level, (at) => { // with its Undo
    const { text, hint } = was.on(at) ?? was
    return { text, hint: [hint, said(at)].filter(Boolean).join(' ') }
  }) })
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

const binds = computed(() => (isBlank.value ? [] : known.value?.binds ?? []))
watch([toRun, onLakes, () => profile.value?.name], askSoon, { immediate: true })

// -- a run ------------------------------------------------------------------------------------

/** What a run is of, as it was pressed. The question about production is answered later: what was
 * asked about is what runs, what stands over its rows and what "Save all rows" writes. */
interface Pressed extends Sent { sql: string; on: string; engine: string; called: string; size: number; binds: Bind[] }
/** Whose rows show, on the profile as the console had it when they began: this page may not have
 * heard yet that it was changed. */
const running = shallowRef<Pressed & { profile: Profile | null } | null>(null)
const fields = useTemplateRef('fields')
const whyNot = computed(() => {
  if (!page.value || !given.value) return 'What there is to run on is being asked for'
  if (!onLakes.value && !profile.value) return 'Pick what it runs on first'
  return isBlank.value ? 'There is no statement to run' : null
})
const does = computed(() => (part.value && sure.value ? `Run ${called.value}` : 'Run'))

/** Take what runs now, when all of it is known; else say why not, where its reader is. */
async function press(): Promise<Pressed | null> {
  if (!await ready(refusal())) return null
  if (known.value?.issue) {
    failed.value = take().placed(known.value.issue)
    return null
  }
  const values = binds.value.length ? fields.value?.given() : []
  if (!values || !given.value) return null
  keep()
  const { sql = '', called: its, placed } = take()
  return { sql, called: its ?? 'the statement', placed, on: on.value, engine: engine.value, size: given.value.size, binds: values }
}
const run = () => alone(async () => {
  const now = await press()
  if (now) await begin(now)
})
/** `said`: its reader says yes to the question about it with this. */
async function begin(now: Pressed, said = false): Promise<void> {
  const { sql, size, placed } = now
  const lakes = now.on === LAKES
  const begun = await send({
    path: ['scratch', 'rows'],
    body: { sql, size, profile: lakes ? null : now.on, binds: now.binds, ...(lakes ? {} : { yes: yeses.idOf(now.on), said }) },
    ran({ profile: its }) {
      const from = lakes ? `the lakes of ${levelName}` : `${now.on}, ${its?.environment ?? 'no environment'}`
      return {
        from: `${from}, ${now.called}`, what: 'query', size, placed,
        all: everyRow(sql, lakes ? null : now.on, now.engine, now.binds, 'rows', from),
      }
    },
    placed, on: now.on, again: () => void alone(() => begin(now, true)),
  })
  if (!begun) {
    // the console may have taken the yes before that: the band would say that the next run asks
    if (said) void yeses.end(now.on).catch(() => undefined)
    return
  }
  const { profile: its = null } = begun
  if (its && page.value) page.value = { ...page.value, profiles: page.value.profiles.map((one) => (one.name === its.name ? its : one)) }
  if (begun.problems.length) return // told before any yes was looked at
  if (!lakes) yeses.takes(now.on, begun.yes)
  if (yeses.until(now.on) && closed && notice.value === closed) hide() // it is true no more
  if (!begun.asks.length) running.value = { ...now, profile: its }
}
/** The question is answered with no: it can't be said yes to any more. */
function refuse(): void {
  const name = asks.value?.on ?? ''
  asks.value = null
  void yeses.end(name).catch(() => undefined) // it has no yes, whatever becomes of this
}
const wouldHold = useUntil(() => asks.value?.holds ?? null)
watch(() => shown.value?.error, (error) => { if (error) void look() }) // the profile may be another one now
function toRows(): void {
  if (!results.value?.toRows()) tell('No rows to go to yet')
}

// -- the names that the box offers ------------------------------------------------------------

const lakes = useLakeNames(level, () => onLakes.value)
const own = useProfileNames(level, () => profile.value, yeses, true, () => sqlBox.value?.offer())
const last = useLastColumns(() => shown.value, () => running.value?.on, () => on.value)
const names = computed<Known>(() => ({ ...(onLakes.value ? { tables: lakes.tables.value } : { tables: own.tables.value, unread: own.says.value, none: own.none.value }), binds: given.value ? namesGiven(given.value) : [], last: last.value }))
/** Whether the last run named what the profile does not have, which the names that are kept may still have. */
const missed = computed(() => NO_SUCH.has(shown.value?.error?.code ?? '') && running.value?.on === on.value)
const offers = computed(() => {
  const its = onLakes.value ? lakes.says.value : own.offers.value
  if (!last.value.length) return its
  return `${its ?? 'SQL words, and the names in the text'}, and the columns of the last result`
})
/** The operation that changes what a refused statement would: a lake's table has one. */
const changesIt = computed(() => (shown.value?.error?.code === 'READ_ONLY_SQL' && running.value?.on === LAKES ? 'dataset.write' : null))

// -- a name for it, and a text again ----------------------------------------------------------

const saving = shallowRef<{ sql: string; engine: string; called: string } | null>(null)
const whyNoName = computed(() => {
  if (fixed.value) return fixed.value
  if (!onLakes.value && !profile.value) return 'Pick what it runs on first'
  if (isBlank.value) return 'There is no statement to save'
  return sure.value && (part.value?.many ?? 1) > 1 ? 'More than one statement is picked' : null
})
function nameIt(): void {
  failed.value = refusal() // of a very long text it is known only now
  if (!failed.value) saving.value = { sql: sqlNow() ?? '', engine: onLakes.value ? OVER_LAKES : engine.value, called: large(calledNow() ?? 'the statement') }
}

/** Put a statement into the box, and the cursor at it. `more` is what else the notice says of it, asked
 * once it is there. `back`: what else an Undo takes back. */
async function putIn(its: string, more: () => { hint: string | null; act?: Notice['act'] }, back?: () => void): Promise<void> {
  const was = text.value
  const { sql, at, where } = put(was, its, engine.value)
  if (where !== 'there') write(sql)
  await nextTick()
  take() // what an earlier run says of its text later is of no word here
  if (sqlBox.value) place(sqlBox.value, sql, at)
  if (where === 'there') tell('It is in the box already: the cursor is at it', { ...more(), on: awayFrom(level, 'that statement was on the Scratch page already.') })
  else {
    const said = where === 'end' ? 'Put at the end of the box' : 'Put at the start of the box, as a quote or a comment there never ends'
    changed(said, inPage(level, 'a statement was put in the Scratch page', async () => {
      if (text.value !== sql) throw changedSince('the Scratch page was typed on since')
      write(was)
      back?.()
    }), more())
  }
}
function putBack(one: LastText): Promise<void> {
  const its = one.profile ?? LAKES
  const about = its === LAKES ? 'the lakes' : visible(its)
  const offered = its === LAKES || page.value?.profiles.some(({ name }) => name === its)
  const elsewhere = its === on.value ? null : `It ran on ${about}${offered ? `, and the box is on ${onLakes.value ? 'the lakes' : visible(on.value) || 'nothing yet'}` : ', which is not offered here any more'}.`
  return putIn(one.sql, () => ({ hint: elsewhere, act: elsewhere && offered ? nextAct(`Pick ${about}`, () => pick(its), level, 'Pick where it ran') : undefined }))
}

// -- a statement that another page has for this one -------------------------------------------

const carried = shallowRef(carriedTo(level)) // until it is in the box
const isOpen = ref(false) // whether the box says already what it would run
function hearsBox(now: Parameters<typeof hears>[0]): void {
  hears(now)
  isOpen.value = true
}
/** It is for the lakes, so that is what the box is on then. What was typed here before is known first:
 * it is never written over. */
async function bring({ sql, from, runs }: Carried): Promise<void> {
  const before = on.value
  const moved = before !== LAKES
  pick(LAKES)
  // that statement, or none: a box of one statement sends the comments around it too
  const isAtIt = () => {
    const its = onlyOf(sql, engine.value)
    return its !== null && onlyOf(sqlNow() ?? '', engine.value) === its
  }
  let runsNow = false
  await putIn(sql, () => {
    runsNow = runs && isAtIt()
    const hint = [
      `It is from the page of ${visible(from)}.`, moved && `The box is on the lakes now, and no more on ${visible(before)}.`,
      !runs && 'Run it when you are ready.', runs && !runsNow && 'It did not run: put the cursor in it, and run it.',
    ]
    return { hint: hint.filter(Boolean).join(' ') }
  }, () => { if (moved && onLakes.value) pick(before) })
  if (runsNow) await run()
}
watch(() => isRead.value && isOpen.value && !!page.value, (can) => {
  const now = carried.value
  if (!can || !now) return
  carried.value = null
  void bring(now)
})

const letValues = holdValues(level, SCRATCH)
onBeforeUnmount(() => {
  letValues()
  keeper.leave()
})
</script>

<template>
  <section class="page">
    <QueriesHead :level="level" :library="library" :taken="!!keeper.state.other" />
    <ErrorBox v-if="unasked && !page" :issue="unasked">What a statement can run on is not known yet. It is asked for again.</ErrorBox>
    <ErrorBox v-if="unread" :issue="unread">What was typed here before can’t be read yet. It is asked for again.</ErrorBox>
    <p v-if="carried && (unasked || unread)" class="small"><b>The statement from the page of {{ visible(carried.from) }} waits:</b> it goes into the box once it is known what stands there.</p>
    <KeptBox :keeper="keeper" what="The Scratch page" name="the Scratch page" :fixed="fixed" @gone="sqlBox?.focus()">
      <template #default="{ text: other }"><SqlEditor :model-value="other.sql" label="The text that was typed elsewhere" :engine="engine" read-only /></template>
    </KeptBox>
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
          <SavedLine role="status" :look="kept[0]" :text="kept[1]" />
          <KeyButton act="keepVersion" :unavailable="whyNoName" @press="nameIt">Save as query…</KeyButton>
          <KeyButton act="doIt" look="main" :unavailable="whyNot ?? (starting ? 'It is being started' : null)" @press="run">{{ does }}</KeyButton>
        </span>
      </div>
      <p v-if="!onLakes && !profile" class="small"><b>It ran on {{ visible(on) }} last, which is not offered here any more:</b> it was archived or renamed, or is no database now. Pick what to run on.</p>
      <div v-if="profile?.production" class="scratch-band" :class="{ 'is-open': openUntil }" role="status">
        <span class="grow">
          <template v-if="openUntil"><b>Production, open until <TimeOf :at="openUntil" />.</b> Runs on {{ visible(on) }}, and its names, do not ask until then, or until you leave this page.</template>
          <template v-else><b>Production.</b> The next run asks first. After your yes this page does not ask again for 30 minutes.</template>
        </span>
        <KeyButton v-if="openUntil" act="askAgain" small @press="askAgain">Ask again from now on</KeyButton>
      </div>
      <SqlEditor ref="sqlBox" v-model="text" label="SQL of the Scratch page" :engine="engine" runs :known="names" :says="offers" @chooses="hearsBox" @to-rows="toRows" @wants="own.wants">
        <template v-if="profile" #names><NamesOf :level="level" :of="profile" :names="own" :yeses="yeses" runs :keyless="live" :missed="missed" /></template>
      </SqlEditor>
      <p v-if="fixed" class="small"><b>What you type is kept nowhere:</b> {{ fixed }}. It is on this page until you leave it, and can run.</p>
      <div v-if="binds.length" class="stack scratch-values">
        <b class="small">Values of {{ called }}</b>
        <div class="run-fields"><BindFields ref="fields" :level="level" :query="SCRATCH" :engine="engine" :binds="binds" :problems="problems" @kind="keep" /></div>
        <p class="muted small">The values reach only the {{ onLakes ? 'query' : 'database' }}: no run, error or log keeps them, but for a date word such as <code>@yesterday</code>, which the run keeps with the day it was. They stay in this page until you leave it.</p>
      </div>
    </section>
    <p v-else-if="!unasked" class="muted">Asking what there is to run on…</p>
    <ErrorBox v-if="failed" :issue="failed" />
    <template v-if="shown && running">
      <p class="scratch-ran" :title="visible(running.sql.slice(0, 2000))"><b class="small">{{ large(running.called) }} on {{ running.on === LAKES ? 'the lakes' : visible(running.on) }}</b> <OnWhat v-if="running.profile" :lakes="false" :environment="running.profile.environment" :production="running.profile.production" /> <span class="mono">{{ visible(running.sql.slice(0, 500).replace(/\s+/g, ' ').trim()) }}</span></p>
      <ResultCard ref="results" :level="level" name="the Scratch page" :now="shown" :whole="whole" @next="next" @end="end()" />
      <div v-if="changesIt" class="row"><KeyButton act="openForm" @press="router.push(pageIn(level, 'commands', changesIt))">Open the form of {{ changesIt }}</KeyButton></div>
    </template>
    <EmptyState v-if="given && page && isBlank && !shown" title="Nothing typed yet: the box above is ready">
      <span v-if="page.profiles.length">Type a SELECT and press Ctrl+Enter, for example <code>select count(*) from orders</code>. Several can stand in the box, each ended by a semicolon: the one at the cursor runs.</span>
      <span v-else>{{ levelName }} has no profile of a database yet, so only its lake tables can be asked. Add one with <TypedCommand :command="`--tenant ${level} vault add NAME --platform oracle`" />.</span>
      <span class="muted"><template v-if="!fixed">What you type is kept for {{ levelName }} until you take it out. </template>This page only reads, so nothing here can change data.</span>
    </EmptyState>
    <LastTexts :level="level" :after="`${shown?.runId ?? ''} ${shown?.state === 'ended'}`" @put="putBack" />
    <p class="muted small">This page only reads. Run history keeps the text of what ran, with passwords left out, and never a value or a row.</p>
    <SaveScratch v-if="saving" :level="level" v-bind="saving" :saved="count" @close="saving = null" />
    <ConfirmBox v-if="asks" over danger :title="visible(asks.said)" keep="Don’t run it" does="Run it on production" @keep="refuse" @act="asks.again()">
      <span>Only what reads can run, and its load is on the database that people work with.</span>
      <span>After your yes, this page runs on {{ visible(asks.on) }} without asking until <TimeOf :at="wouldHold" /> ({{ Math.round(asks.holds / 60) }} minutes), or until you leave it.</span>
    </ConfirmBox>
  </section>
</template>
