<script setup lang="ts">
// Ctrl+K: any artifact by part of its name, any document by its text, a query by its SQL, a task by its
// description, a table by a column, any operation, any screen, any level, from the keyboard alone. It begins
// things in plain words (`begins.ts`), does what the page under it can, and ends with a new note.
// In Global it says how many match in each level, never which.
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { countMatches, useAcross } from '../across'
import { ACTS } from '../acts'
import { type Failure, failureOf, get, inLevel, once } from '../api'
import { beginsLike, newNote, noteHint } from '../begins'
import ErrorBox from '../components/ErrorBox.vue'
import KeyButton from '../components/KeyButton.vue'
import KeyHint from '../components/KeyHint.vue'
import MarkedText from '../components/MarkedText.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import TimedWords from '../components/TimedWords.vue'
import WarningList from '../components/WarningList.vue'
import { giveBack } from '../focus'
import { levelsLike, openLevel, screenIn, screensLike, type Way } from '../goto'
import { type PageAct, pageActs, shownKeys, useKey, useOwnKeys, usePartKeys, type Wanted } from '../keys'
import { labelOf, pageIn, start } from '../levels'
import { lookingFor, type Place } from '../looking'
import { bare, holds, marked, type Piece, piecesOf, wordsOf } from '../marks'
import { closeBox, openOver } from '../modal'
import { useSecond } from '../moment'
import { type Kept, type Pin, sortOf, stateOf, usePages } from '../pages'
import { usePinning } from '../pinning'
import { usePicker } from '../picker'
import { usePoll } from '../poll'
import { BY_DIGIT, calledIn, isPersonals, keyOf as keptBy, useQuicks, wayTo, wordOf } from '../quicks'
import { RECENT } from '../screens'
import { number, visible } from '../text'
import { openIn, opensInPersonal } from '../screens/artifacts/address'
import type { Hits, Saved } from '../screens/artifacts/shapes'
import { placeOf } from '../screens/documents/views'
import { besidesOf, FROM, headOf, howFar, inWords, isOnlyName, keyOf, lineOf, nameOf, placeOfHit, tablesAsOf, useClosest, useDeeper, useStanding } from '../screens/search/deeper'
import { askOperations, lookedFor, matching, onlyOperations, type Operation } from '../screens/search/operations'

/** `aside`: it was opened from the page beside. */
const props = defineProps<{ level: string | null; aside?: boolean }>()
type Where = 'here' | 'tab' | 'beside'
const emit = defineEmits<{ close: []; keys: []; do: [does: () => void]; open: [place: Place, where: Where, press?: Wanted] }>()
const router = useRouter()

const PAUSE = 80 // ms without typing, before the artifacts are asked for
const MOST = 8 // artifacts, and operations beside them
const FEW = 4 // of each that is looked into deeper
const STOOD = 250 // ms without typing, before anything is looked into deeper: nobody waits for what they type on from
const GRACE = 300 // ms for those to answer, before they show as they come
const LONG = 1000 // ms that the names may take, before the rest is looked for all the same
const LETTERS = 500 // that the field takes: the server looks for no longer text
const AGAIN = 250 // ms between two looks at what else the page can do, as it may still be loading
const SEEN = 300 // ms in which nobody can have seen that another line stands there now
/** One with no `to` is the sheet of keys, or what the page can do (`act`). `press`: what is pressed on the page that opens.
 * `begin`: what it does right here, over the page; one with a `to` as well opens that in a tab or beside. `why`: it can't be picked now. */
interface Pick extends Omit<Way, 'to'> { under?: Piece[]; to?: Place; quiet?: boolean; act?: PageAct; press?: Wanted; begin?: () => void; why?: string | null }
interface Group { name: string; picks: Pick[]; old?: boolean; /** Said once, beside its name. */ besides?: string }

const here = shallowRef(pageActs()) // before this is over the page
useOwnKeys(true)
let isTaken = false // by an Enter or a click, which may come twice
useSecond({ isBy: () => isTaken })
const box = useTemplateRef('box')
const field = useTemplateRef('field')
const before = document.activeElement // it has the focus again when nothing is picked
let picked = false
onMounted(() => {
  openOver(box.value)
  field.value?.focus()
})
onBeforeUnmount(() => {
  closeBox(box.value)
  if (!picked) giveBack(before)
})

const typed = ref('')
const looked = computed(() => lookedFor(typed.value))
const words = computed(() => wordsOf(looked.value))
/** As the server looks for them in a name. */
const inNames = computed(() => words.value.map(bare))
/** What came to the page since stands under what it had: while nothing is typed that is the end of the list,
 * and with another letter the list is another. The page beside has no keys while the focus is in here. */
function takeLater(): void {
  if (props.aside) return
  const more = pageActs(true).filter(({ act }) => !here.value.some((one) => one.act === act))
  if (more.length) here.value = [...here.value, ...more]
}
watch(typed, takeLater, { flush: 'sync' })
const looks = window.setInterval(() => { if (!typed.value) takeLater() }, AGAIN)
onBeforeUnmount(() => clearInterval(looks))
/** The text the artifacts are asked for; '' for none. */
const wanted = computed(() => (props.level === null || onlyOperations(typed.value) ? '' : looked.value))

const saved = shallowRef<Saved>({ views: [] })
const { pages, failure: notKnown, warnings: pageWarnings } = usePages(() => props.level)
const quicks = useQuicks(() => props.level)
/** Pinned and Recent as the menu has them, and once something is typed those of all that is known which are called so.
 * They are known at once, so they stand first: nothing that comes later moves them. But `runs`, which were opened
 * lately and have the name of their operation, stand under it: who types that wants the operation. */
const standsIn = computed(() => {
  if (onlyOperations(typed.value) || !looked.value || !pages.value) return onlyOperations(typed.value) || !quicks.value ? null : { ...quicks.value, runs: [] }
  const { pins, recent } = pages.value
  const isPinned = new Set(pins.map(keptBy))
  const those = recent.filter((one) => !isPinned.has(keptBy(one)) && holds(calledIn(one), inNames.value))
  return {
    pins: pins.filter((one) => holds(`${calledIn(one)} ${one.title}`, inNames.value)),
    recent: those.filter(({ type }) => type !== 'run').slice(0, MOST), runs: those.filter(({ type }) => type === 'run').slice(0, MOST), opened: 0,
  }
})
const isStanding = computed(() => !!looked.value && !!(standsIn.value?.pins.length || standsIn.value?.recent.length))
/** The artifacts that are among those: each is one line. */
const stand = computed(() => new Set(isStanding.value ? [...standsIn.value?.pins ?? [], ...standsIn.value?.recent ?? []].flatMap(({ id }) => id ?? []) : []))
const { openGone } = usePinning(() => props.level)
const operations = shallowRef<Operation[]>([])
const listed = ref(props.level === null) // in Global there is nothing to ask for
const { failure: notListed, warnings: listWarnings } = usePoll({
  ask: (signal) => props.level === null ? Promise.resolve(null) : Promise.all([
    get<Saved>(inLevel(props.level, 'views'), {}, signal), askOperations(props.level, signal),
  ]),
  got: (answer) => {
    if (answer) [saved.value, operations.value] = answer
    listed.value = true
  },
  every: () => null,
  own: 'all',
})

// what is typed is asked for after a pause; an answer to an earlier text is dropped (usePoll)
const asked = ref('')
let pause: number | undefined
watch(wanted, (text) => {
  clearTimeout(pause)
  if (text) pause = window.setTimeout(() => { asked.value = text }, PAUSE)
  else asked.value = ''
})
onBeforeUnmount(() => clearTimeout(pause))
const found = shallowRef<{ of: string; hits: Hits['artifacts']; failure?: Failure }>({ of: '', hits: [] })
const { warnings: foundWarnings } = usePoll({
  ask: async (signal) => {
    const of = asked.value
    if (!of) return { of, hits: [] }
    try {
      const { artifacts } = await get<Hits>(inLevel(props.level ?? '', 'search'), { text: of, part: true, limit: MOST }, signal)
      return { of, hits: artifacts }
    } catch (error) {
      return { of, hits: [], failure: failureOf(error) }
    }
  },
  got: (answer) => { found.value = answer },
  every: () => null,
  key: () => asked.value,
  own: 'all',
})
/** Whether what is shown of the artifacts is of an earlier text. */
const old = computed(() => !!wanted.value && found.value.of !== wanted.value)
/** Whether something is still to come. Nothing is marked by itself before all is there: what
 * comes first in the list is what Enter opens, and an artifact may come above what is shown. */
const waiting = computed(() => old.value || !(listed.value || notListed.value) || !(props.level === null || pages.value || notKnown.value))

// what says it elsewhere comes after the names, and under everything else
const deep = ref('')
let stood = 0 // when a letter was typed last
let later: number | undefined
watch(wanted, () => { stood = performance.now() }, { flush: 'sync' })
watch([wanted, old], ([text, still]) => {
  clearTimeout(later)
  if (deep.value !== text) deep.value = ''
  if (text.length > 1 && !deep.value) later = window.setTimeout(() => { deep.value = text }, Math.max(0, stood + (still ? LONG : STOOD) - performance.now()))
}, { flush: 'sync' })
onBeforeUnmount(() => clearTimeout(later))
const deeper = useDeeper(() => props.level, () => (deep.value ? { text: deep.value, limit: FEW } : null), () => props.level !== null && !typed.value)
const { standing, isLate } = useStanding(deeper, GRACE)
const seeking = computed(() => wanted.value.length > 1 && !FROM.every(deeper.isWhole))

const warnings = computed(() => once([...listWarnings.value, ...pageWarnings.value, ...foundWarnings.value, ...deeper.failures.value]))
const failure = computed(() => (old.value ? null : found.value.failure) ?? notListed.value ?? notKnown.value)

// Global: how many match in each level
const counts = useAcross(
  (level, signal) => countMatches(level, looked.value, signal),
  () => (props.level === null && looked.value && !onlyOperations(typed.value) ? looked.value : null), 3 * PAUSE,
)

/** What a person may type who looks for the sheet of keys. */
const KEYS_LIKE = 'keys of this page, keyboard, shortcuts, help, f1'
const plain = (text: string): Piece[] => [{ text, hit: false }]
const artifactPick = (group: string, one: { id: string; name: string; type: string; status: string; kind: string | null; gone?: boolean }): Pick => ({
  key: `${group} ${one.id}`, label: marked(one.name, inNames.value),
  hint: [sortOf(one), stateOf(one), opensInPersonal(props.level, one) ? 'opens in Personal' : ''].filter(Boolean).join(' · '),
  to: openIn(props.level, one),
})
/** One of the menu's two lists. The pin of what is gone says so, and goes; one with a name of its own says what it is. */
function keptPick(one: Kept | Pin, level: string): Pick {
  const { place = 0, own_name = null, title = '' } = 'place' in one ? one : {}
  const isGone = !!place && one.gone
  return {
    key: `${place ? 'pin' : 'recent'} ${keptBy(one)}`, label: marked(calledIn(one), inNames.value),
    hint: [own_name ? visible(title) : '', wordOf(one), isPersonals(one) ? 'Personal' : '', stateOf(one), one.id !== null && opensInPersonal(level, { ...one, id: one.id }) ? 'opens in Personal' : '', place && place <= BY_DIGIT ? `G ${place}` : ''].filter(Boolean).join(' · '),
    to: isGone ? undefined : wayTo(level, one), begin: isGone ? () => openGone(one as Pin, router) : undefined,
  }
}
const operationPick = ({ name, help, in: runsIn }: Operation): Pick => ({
  key: `operation ${name}`, label: marked(name, words.value), under: marked(help, words.value),
  hint: runsIn === 'runtime' ? 'starts a job' : 'operation', to: pageIn(props.level, 'commands', name),
})

// nothing at all: one or two that are called nearly so. Only the arrows mark one of these: nobody typed it
const isNothing = computed(() => !!looked.value && !waiting.value && !seeking.value && !there.value.length)
const { close, isAsking } = useClosest(() => props.level, () => (isNothing.value ? wanted.value : ''))
const LATER = [...FROM, 'close'] // the groups that come after the others
let moved = 0 // when one of them came to stand where something else was before
watch([standing, close], () => { moved = performance.now() })
const groups = computed<Group[]>(() => (close.value.length
  ? [{ name: 'Similar names', picks: close.value.map((hit) => ({ ...artifactPick('close', hit), quiet: true })) }]
  : there.value))
/** What is slow, in words: said once the others had their time, or while nothing else is there. */
const stillIn = computed(() => (!seeking.value || waiting.value || (!isLate.value && shown.value.length) ? '' : inWords(FROM.filter((from) => !deeper.isWhole(from)))))
const asOf = computed(() => (deeper.isWhole('columns') && !standing.value.some(({ from }) => from === 'columns') ? tablesAsOf(deeper.told.columns.value) : ''))
/** What is said elsewhere, but for what was found by its name: that is one line. */
function deepGroups(level: string): Group[] {
  const named = new Set([...found.value.hits.map(({ id }) => id), ...stand.value])
  return standing.value.map((one) => ({
    name: headOf(one), besides: besidesOf(one, deeper.told.columns.value),
    picks: one.hits.filter(({ id }) => id === null || !named.has(id)).slice(0, FEW).map((hit) => {
      const line = lineOf(hit)
      return {
        key: `${one.from} ${keyOf(hit)}`, label: nameOf(hit, words.value), under: isOnlyName(hit.name, line) ? undefined : line,
        hint: [HINTS[one.from], howFar(hit)].filter(Boolean).join(' · '), to: placeOfHit(level, hit),
      }
    }),
  }))
}
const HINTS = { sql: 'query', tasks: 'task', columns: 'table' }

const some = computed(() => (props.level === null ? [] : matching(operations.value, words.value)))
const begins = computed(() => (onlyOperations(typed.value) ? [] : beginsLike(words.value, props.level)).map(({ name, ...one }) => ({
  ...one, key: `begin ${name}`, label: marked(name, words.value),
})))
/** What the page can do, but for what is begun above: all of it while nothing is typed, when only the
 * arrows mark one. */
const actPicks = computed<Pick[]>(() => (onlyOperations(typed.value) ? [] : here.value.filter(({ act, does }) => holds(does, words.value)
  && !begins.value.some(({ press }) => press?.act === act && press.does === does))).map((act) => ({
  key: `act ${act.act} ${act.does}`, label: marked(act.does, words.value), act, quiet: !looked.value,
  hint: [act.goes ? 'goes to its button' : '', shownKeys(ACTS[act.act]).join('+')].filter(Boolean).join(' · '),
})))
/** Those that are called just what was typed: they come before an operation that only has the word. */
const calledSo = computed(() => (some.value.length ? actPicks.value.filter(({ act }) => !!act && !!looked.value && wordsOf(act.does).map(bare).join(' ') === inNames.value.join(' ')) : []))
const screens = computed(() => screensLike(onlyOperations(typed.value) ? '' : looked.value, props.level))
/** What there is, but for what is only called nearly so. */
const there = computed<Group[]>(() => {
  const all: Group[] = [{ name: 'Go to', picks: screens.value.first }]
  const { level } = props
  // before the operations when Enter opens a screen anyway, when its thing is named, or it is called so and none
  // of them is: who types an operation's name gets that
  const doIt = { name: 'Do it', picks: begins.value, besides: begins.value.find(({ why }) => why)?.why ?? undefined } // one reason for all: the level's
  const isBefore = screens.value.first.length > 0 || begins.value.some(({ isNamed }) => isNamed) || begins.value.some(({ isCalled }) => isCalled) && !some.value.some(({ name }) => holds(name, [words.value.join(' ')]))
  if (level !== null) {
    const { pins = [], recent = [], opened = 0 } = standsIn.value ?? {}
    all.push({ name: 'Pinned', picks: pins.map((one) => keptPick(one, level)) })
    all.push({ name: 'Recent', picks: [
      ...recent.map((one) => keptPick(one, level)),
      ...(opened ? [{ key: 'recent all', label: plain('All of them'), hint: `${number(opened)} opened lately`, to: screenIn(level, RECENT) }] : []),
    ] })
  }
  if (level !== null && !looked.value && !onlyOperations(typed.value)) {
    all.push({ name: 'Saved views', picks: saved.value.views.filter((view) => view.pinned).map((view) => ({ key: `view ${view.name}`, label: plain(view.name), hint: 'saved view', to: placeOf(view, level) })) })
  }
  if (wanted.value) {
    all.push({
      name: 'Artifacts', old: old.value,
      picks: found.value.hits.filter(({ id }) => !stand.value.has(id)).map((hit) => {
        const pick = artifactPick('artifact', hit)
        const under = piecesOf(hit.snippet)
        if (!hit.in_text) return { ...pick, under: isOnlyName(hit.name, under) ? undefined : under }
        // who types its name gets it where it was left, as before; else it opens at the line that shows
        return holds(hit.name, inNames.value) ? pick : { ...pick, under, to: placeOfHit(level ?? '', hit, found.value.of) }
      }),
    })
  }
  if (isBefore) all.push(doIt)
  all.push({ name: 'On this page', picks: calledSo.value })
  if (level === null) {
    all.push({
      name: 'Levels',
      picks: (start.value?.levels ?? []).map(({ name }) => ({
        key: `level ${name}`, label: plain(labelOf(name)), hint: looked.value ? (counts.value[name] ?? '…') : 'level',
        to: looked.value && !onlyOperations(typed.value)
          ? lookingFor(pageIn(name, 'search'), looked.value)
          : pageIn(name, 'artifacts'),
      })),
    })
  } else if (looked.value || onlyOperations(typed.value)) {
    all.push({ name: 'Operations', picks: (onlyOperations(typed.value) ? some.value : some.value.slice(0, MOST)).map(operationPick) })
    all.push({ name: 'Recent', picks: (standsIn.value?.runs ?? []).map((one) => keptPick(one, level)) })
  }
  if (!isBefore) all.push(doIt)
  if (looked.value && !onlyOperations(typed.value)) {
    all.push({ name: 'Another level', picks: levelsLike(words.value, level, router.currentRoute.value.path).map((one) => ({ ...one, begin: () => openLevel(router, one.level, level) })) })
    all.push({ name: 'Screens', picks: screens.value.others })
    if (words.value.every((word) => KEYS_LIKE.includes(word))) {
      all.push({ name: 'Keys', picks: [{ key: 'keys', label: marked('Keys of this page', words.value), hint: ACTS.keys }] })
    }
  }
  all.push({ name: 'On this page', picks: actPicks.value.filter((pick) => !calledSo.value.includes(pick)) })
  if (level !== null) all.push(...deepGroups(level))
  return all.filter(({ name, picks }) => picks.length || (name === 'Artifacts' && old.value))
})
/** The last line, whatever else there is. */
const note = computed<Pick>(() => {
  const text = typed.value.trim()
  const under = typed.value.length < LETTERS ? undefined : plain(`Its first ${LETTERS} letters: this field takes no more, so paste a longer text there`)
  return { key: 'new note', label: plain(text ? `New note: “${text}”` : 'New note'), under, hint: noteHint(props.level), quiet: true, ...newNote(text, props.level) }
})
/** Why it can't be made, unless that is said over the others already. */
const noteWhy = computed(() => (groups.value.some(({ besides }) => besides === note.value.why) ? null : note.value.why))
const shown = computed(() => groups.value.flatMap((group) => (group.old ? [] : group.picks)))
const picks = computed(() => [...shown.value, note.value].filter(({ why }) => !why))
// nothing comes above a screen that starts with what is typed, nor above a pin that is called so: they need no waiting for
const { id, chosen, active, optionId, move } = usePicker(
  () => picks.value, () => !waiting.value || !!screens.value.first.length || isStanding.value, () => !waiting.value && !seeking.value && !isAsking.value,
)

/** Enter was pressed before all was there: the first opens once it is. */
const toOpen = ref<Where | null>(null)
watch(typed, () => { chosen.value = null })
watch([typed, chosen], () => { toOpen.value = null })
watch([waiting, active, seeking], () => {
  const where = toOpen.value
  if (!where || waiting.value || (!active.value && seeking.value && !failure.value)) return
  toOpen.value = null
  // what the page would do is seen first: it is marked, and the next Enter does it
  if (active.value && !active.value.act && !failure.value) open(where)
})
function open(where: Where, pick = active.value): void {
  if (pick) {
    const does = pick.begin ?? pick.act?.press
    if (does && where !== 'here' && !pick.to) return // in another tab, or beside, the page is another one
    isTaken = true
    if (does && where === 'here') return emit('do', does)
    if (!pick.to) return emit('keys')
    picked = !pick.press // the page has the focus again when the button is one of its own
    emit('open', pick.to, where, pick.press)
  } else if (waiting.value || seeking.value) {
    clearTimeout(pause)
    asked.value = wanted.value
    toOpen.value = where
  }
}
useKey(() => 'open', () => open('here'), { does: () => 'Open it' })
useKey(() => 'openInTab', () => open('tab'), { does: () => 'Open it in a tab' })
useKey(() => 'openBeside', () => open('beside'), { does: () => 'Open it beside' })
useKey(() => 'search', () => emit('close'), { does: () => 'Close' })
usePartKeys({
  name: 'In the list', at: () => field.value, later: 'The arrows walk the list from the field.',
  lines: () => [['Walk the list', 'ArrowUp | ArrowDown'], ...(props.level === null ? [] : [['Operations only', '>'] as const])],
})
function openAt(event: MouseEvent, pick: Pick): void {
  if (pick.why) return
  chosen.value = pick.key
  if (moved && performance.now() < moved + SEEN && (pick === note.value || LATER.some((from) => pick.key.startsWith(`${from} `)))) return // the click was meant for what stood there
  open(event.ctrlKey || event.metaKey ? 'tab' : event.altKey ? 'beside' : 'here', pick)
}
const all = computed(() => lookingFor(pageIn(props.level, 'search'), typed.value.trim()))
function openAll(): void {
  picked = true
  emit('open', all.value, 'here')
}

const said = computed(() => {
  if (toOpen.value) return 'Looking… The first one opens'
  if (waiting.value) return 'Looking…'
  const { length } = shown.value
  if (seeking.value) return length ? `${length} to pick from, and still looking` : 'Still looking…'
  return length ? `${length} to pick from` : `Nothing ${warnings.value.length ? 'that could be looked into ' : ''}matches`
})
</script>

<template>
  <dialog
    ref="box" class="palette" aria-label="Search and commands" @cancel.self.prevent="emit('close')"
    @click.self="emit('close')"
  >
    <div class="palette-field">
      <ShapeIcon shape="search" />
      <input
        ref="field" v-model="typed" type="search" role="combobox" aria-label="Search and commands" aria-expanded="true"
        aria-autocomplete="list" :aria-controls="`${id}-list`" :aria-activedescendant="optionId(active)" :maxlength="LETTERS"
        autocomplete="one-time-code" form="nowhere" spellcheck="false"
        :placeholder="level === null ? 'Count what matches in each level, or go to a screen' : 'Open anything by part of its name, a document by its text, or type an operation'"
        @keydown.down.exact.prevent="move(1)" @keydown.up.exact.prevent="move(-1)"
      >
      <KeyButton act="cancel" small @press="emit('close')">Close</KeyButton>
    </div>
    <div :id="`${id}-list`" role="listbox" aria-label="What there is to open" :aria-busy="waiting">
      <div class="palette-list">
        <p v-if="isNothing && !failure" class="palette-none">
          Nothing {{ warnings.length ? 'that could be looked into ' : '' }}matches “{{ visible(looked) }}”. Try part of a name, a tag, a word of a document or of a query’s SQL, or an operation such as artifacts.link.
        </p>
        <div v-for="(group, place) in groups" :key="`${group.name} ${place}`" role="group" :aria-labelledby="`${id}-group-${place}`">
          <div :id="`${id}-group-${place}`" class="palette-group">{{ group.name }}<span v-if="group.old && group.picks.length">: looking…</span><span v-if="group.besides" class="palette-as-of"><TimedWords :text="group.besides" /></span></div>
          <div
            v-for="pick in group.picks" :id="optionId(pick)" :key="pick.key" class="palette-pick" :class="{ 'is-old': group.old || pick.why }" role="option"
            :aria-selected="pick === active" :aria-disabled="pick.why ? 'true' : undefined" @click="openAt($event, pick)"
          >
            <span class="palette-label"><MarkedText :pieces="pick.label" /><span v-if="pick.under" class="palette-under"><MarkedText :pieces="pick.under" /></span></span>
            <span class="palette-hint">{{ visible(pick.hint) }}</span>
          </div>
          <p v-if="!group.picks.length" class="palette-none">Looking…</p>
        </div>
        <p v-if="!failure && !looked && !groups.some(({ name }) => name !== 'On this page')" class="palette-none">
          Nothing is pinned here, and nothing was opened yet. Type part of a name, words of a
          document, <b>new</b> for what can be begun, or
          <KeyHint keys=">" /> for the operations.
        </p>
        <p v-if="stillIn" class="palette-none">Still looking in {{ stillIn }}…</p>
        <p v-if="asOf" class="palette-none"><TimedWords :text="asOf" /></p>
      </div>
      <div
        :id="optionId(note)" class="palette-pick palette-last" :class="{ 'is-old': note.why }" role="option"
        :aria-selected="note === active" :aria-disabled="note.why ? 'true' : undefined" @click="openAt($event, note)"
      >
        <span class="grow">
          <span class="palette-label"><MarkedText :pieces="note.label" /></span>
          <span v-if="noteWhy" class="palette-under">{{ noteWhy }}</span>
          <span v-else-if="note.under" class="palette-under"><MarkedText :pieces="note.under" /></span>
        </span>
        <span class="palette-hint">{{ note.hint }}</span>
      </div>
    </div>
    <div v-if="failure || warnings.length" class="palette-besides">
      <ErrorBox v-if="failure" :issue="failure" />
      <WarningList :warnings="warnings" />
    </div>
    <div class="palette-foot">
      <span><KeyHint keys="ArrowUp" /> <KeyHint keys="ArrowDown" /> move</span>
      <span><KeyHint act="open" /> {{ toOpen ? 'opens the first once it is there' : 'open' }}</span>
      <span><KeyHint act="openInTab" /> in a tab</span>
      <span><KeyHint act="openBeside" /> beside</span>
      <span v-if="level !== null"><KeyHint keys=">" /> operations only</span>
      <KeyButton v-if="level !== null && looked" act="allResults" small @press="openAll">All results</KeyButton>
    </div>
    <span class="hidden" role="status">{{ said }}</span>
  </dialog>
</template>
