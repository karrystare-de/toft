<script setup lang="ts">
// An entry, to read and to change, or a new one. What is typed of its day, time and rule is read by the
// server as it is typed, so the form says the very day that is kept. What is typed is a draft until it is
// saved (`drafts.ts`): Esc closes the form and nothing is lost. One that repeats says which ones a change
// is of: the day it was opened on, or every one.
import { computed, nextTick, onBeforeUnmount, reactive, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { Failure, failureOf, get, inLevel, post } from '../../api'
import type { Change } from '../../changes'
import DraftLine from '../../components/DraftLine.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import OwnKeys from '../../components/OwnKeys.vue'
import PagePin from '../../components/PagePin.vue'
import SaidWords from '../../components/SaidWords.vue'
import { copyText } from '../../copy'
import { near, shortDay } from '../../days'
import { savedUndo, type Texts, type Typing, useDraft } from '../../drafts'
import { useDrafted } from '../../forms'
import { labelOf, pageIn, start } from '../../levels'
import { attempt, awayFrom, changed, tell } from '../../notices'
import { usePoll } from '../../poll'
import { useRecentWhile } from '../../recent'
import { isNotRun } from '../../sending'
import { visible } from '../../text'
import type { Told } from '../../undos'
import ArtifactPicker from '../artifacts/ArtifactPicker.vue'
import { endOf, openIn } from '../artifacts/address'
import type { ArtifactPage } from '../artifacts/shapes'
import RepeatField from '../tasks/RepeatField.vue'
import { isPersonals, titleOf } from '../tasks/tasks'
import { putBack, quoted, remove, saidOfChange, saidOfNew, saidOfSeries, type Scope, sentence } from './changes'
import { commandOf } from './command'
import { aboutOf, type Fields, fieldsOf, paramsOf, textsOf, typedDay, whenOf, withTexts } from './fields'
import { fixedAt, MEANS, NAMES, noTime } from './schedule'
import { type Changed, KINDS, type Reading, type Whole } from './shapes'
import WhichOnes from './WhichOnes.vue'
import { askWhole, isSameDay } from './whole'

const props = defineProps<{
  level: string; today: string
  /** The entry, and the day of it that was opened; none: a new one. */
  id?: string; on?: string | null
  /** What a new one begins with. */
  begins?: Partial<Fields>
  /** Its reader picked that time. */
  timed?: boolean
  /** Makes a change of the page, one at a time. */
  change: Change
  /** Shows what there is now on the page. */
  then: () => unknown
}>()
const emit = defineEmits<{ done: []; join: [address: string]; notes: [one: Whole] }>()

// -- what there is

const day = ref(props.on ?? null) // of the series, that the form is about
const found = shallowRef<Whole | null>(null)
const { failure, now: look } = usePoll<Whole | null>({
  ask: async (signal) => (props.id ? askWhole(props.level, props.id, day.value, signal) : null),
  got: (answer) => {
    if (!answer || (found.value && found.value.edit === answer.edit && found.value.on === answer.on && isOpen.value)) return
    // it was changed under the form: what is typed stays, and the rest says what there is
    const typed = opened.value && paramsOf(form, opened.value)
    found.value = answer
    const next = fieldsOf(answer)
    opened.value = next
    Object.assign(form, typed ? { ...next, ...Object.fromEntries(Object.keys(typed).map((name) => [name, form[name as keyof Fields]])) } : next)
  },
  every: () => null,
  key: () => day.value,
  own: 'failure',
})
const NEW: Fields = { title: '', kind: 'meeting', day: typedDay(props.today), at: '09:00', length: '1 h', all_day: false, free: false, repeat: '', about: [], description: '' }
/** What the fields say while nothing is typed; none of a new one is kept yet. */
const opened = shallowRef<Fields | null>(props.id ? null : { ...NEW, ...props.begins })
const form = reactive<Fields>({ ...NEW, ...props.begins })
const isNew = !props.id
const title = computed(() => (found.value ? titleOf(found.value) : ''))
const route = useRoute()
const page = computed(() => (found.value ? { level: props.level, page: `schedule/${encodeURIComponent(found.value.id)}`, title: title.value } : undefined))
useRecentWhile(() => (found.value && route.params.id !== found.value.id ? page.value ?? null : null))
const isSeries = computed(() => !!found.value?.series)
const theDay = computed(() => (found.value ? shortDay(found.value.day, props.today) : ''))
/** Why nothing of it can be changed here. */
const fixed = computed(() => (!found.value ? null : found.value.removed ? 'It was removed' : fixedAt(props.level, found.value)))

// -- what is typed

const chosen = ref<Scope>('one')
/** Why a change can't be of one day: only the whole series has some of it, or no day was opened. */
const ofAll = computed(() => {
  if (!isSeries.value) return null
  if (!found.value?.on) return 'Open it from a day of a week to change that day alone'
  return 'repeat' in typed.value || 'about' in typed.value ? 'How it repeats and what it is about are of every one' : null
})
const scope = computed<Scope>(() => (ofAll.value ? 'every' : chosen.value))
const which = computed(() => (isSeries.value ? { on: found.value?.on ?? undefined, ...(scope.value === 'every' ? { every: true } : {}) } : {}))
/** What a save would send. */
const typed = computed(() => (opened.value ? paramsOf(form, isNew ? null : opened.value) : {}))
const isTyped = computed(() => (isNew ? JSON.stringify(form) !== JSON.stringify(opened.value) : Object.keys(typed.value).length > 0))

const place = computed(() => (fixed.value || (!isNew && !found.value) ? null : {
  level: props.level, save: isNew ? 'schedule.create' : 'schedule.update', of: found.value?.id, name: isNew ? 'a new entry' : quoted(found.value ?? { id: '', title: '' }),
}))
const draft = useDraft(() => place.value)
let mine: Typing | null = null // what the form shows
const typedHere = ref(false) // since it was opened, and not only before
/** The form as its draft has it. One of another day of the series takes the form there. */
function show(text: Typing | null): void {
  if (!opened.value) return
  const { on, every } = text?.texts ?? {}
  if (isSeries.value && typeof on === 'string' && !isSameDay(on, found.value?.on ?? '') && on !== day.value) return void (day.value = on)
  mine = text
  Object.assign(form, text ? withTexts(opened.value, text.texts) : opened.value)
  if (text) chosen.value = every ? 'every' : 'one'
}
watch(() => [draft.text, draft.isKnown, found.value?.on] as const, ([text, isKnown]) => {
  if (isKnown && text !== mine) show(text)
}, { flush: 'post' })
watch([() => ({ ...form }), scope], () => {
  if (fixed.value || !opened.value || !draft.isKnown) return
  // a new one keeps all of it: another day would come with it when it is opened from there
  const said = isTyped.value ? typed.value : {}
  const texts = textsOf(said, form, which.value)
  if (sameTexts(texts, mine?.texts ?? {})) return
  typedHere.value = true
  const before = textsOf(said, opened.value, {})
  mine = Object.keys(texts).length ? { texts, was: { ...before, ...mine?.was } } : null
  draft.keeper?.typed(mine ?? { texts: {}, was: {} }, !mine)
})
const inOrder = (texts: Texts) => JSON.stringify(Object.entries(texts).sort(([a], [b]) => (a < b ? -1 : 1)))
const sameTexts = (one: Texts, other: Texts) => inOrder(one) === inOrder(other)
/** Nothing is asked and nothing can be typed before the server said what there is, and what was typed. */
const isOpen = computed(() => (isNew || !!found.value) && (!!fixed.value || draft.isKnown))
const ofOtherDay = computed(() => !!props.on && !!found.value?.on && !isSameDay(found.value.on, props.on))
/** A new one was typed before, for another time than the one that was picked now. */
const ofOtherTime = computed(() => isNew && props.timed && !!draft.text && (['day', 'at'] as const).some((name) => props.begins?.[name] !== undefined && draft.text?.texts[name] !== undefined && !typedHere.value && draft.text.texts[name] !== props.begins[name]))

// -- how the server reads it

const PAUSE = 150 // ms after the last letter
const read = shallowRef<{ of: string; said: Reading } | null>(null)
const readFailed = shallowRef<Failure | null>(null)
/** What is asked, after what the entry is now: `15:00` is on another day once it was moved meanwhile. */
const asks = computed(() => (isOpen.value && opened.value && !fixed.value ? JSON.stringify([found.value?.edit, { ...(isNew ? {} : { entry: found.value?.id, ...which.value }), ...whenOf(typed.value) }]) : null))
let pause: number | undefined
let left = false
onBeforeUnmount(() => { left = true; clearTimeout(pause) })
watch(asks, (now) => {
  clearTimeout(pause)
  if (now) pause = window.setTimeout(() => void ask(now), read.value ? PAUSE : 0)
}, { immediate: true })
async function ask(now: string): Promise<void> {
  try {
    const said = await post<Reading>(inLevel(props.level, 'schedule', 'read'), (JSON.parse(now) as [string, object])[1])
    if (left || now !== asks.value) return // something else is typed by now
    read.value = { of: now, said }
    readFailed.value = null
  } catch (error) {
    if (!left && now === asks.value) readFailed.value = failureOf(error)
  }
}
const isRead = computed(() => !!read.value && read.value.of === asks.value)
const wrong = computed(() => (isRead.value ? read.value?.said.wrong ?? null : null))
const reads = computed(() => (read.value && read.value.said.wrong === null ? read.value.said : null))
const wrongAt = (...names: string[]) => (wrong.value && names.includes(wrong.value.param) ? wrong.value : null)
const clash = computed(() => reads.value?.beside.map((one) => `${visible(one.title.replace(/^personal:/, ''))} (${one.when})`).join(', '))

/** How it repeats is kept in the form once the server took it, and as that says it. */
async function repeats(rule: string, refused?: (failure: Failure) => void): Promise<boolean> {
  try {
    const every = isNew ? {} : { entry: found.value?.id, ...(isSeries.value ? { on: found.value?.on, every: true } : {}) }
    const said = await post<Reading>(inLevel(props.level, 'schedule', 'read'), { ...every, ...whenOf(typed.value), repeat: rule || 'none' })
    if (left) return true
    if (said.wrong?.param === 'repeat') {
      const { message, hint } = said.wrong
      refused?.(new Failure({ code: 'INVALID_PARAMS', message, hint, level: props.level }))
      return false
    }
    form.repeat = said.wrong ? rule : said.repeat ?? ''
    return true
  } catch (error) {
    refused?.(failureOf(error))
    return false
  }
}
function pickKind(kind: Fields['kind']): void {
  form.kind = kind
  if (kind !== 'deadline' && !form.length.trim() && !form.all_day) form.length = '1 h'
}
/** Whole days are counted in days, and hours in hours: each is there again when it is switched back. */
const asides = { true: { at: '', length: '' }, false: { at: '09:00', length: '1 h' } }
function wholeDays(is: boolean): void {
  asides[`${!is}`] = { at: form.at, length: form.length }
  Object.assign(form, { all_day: is, ...asides[`${is}`] })
}

// -- what it is about

const picking = ref(false)
const names = reactive(new Map<string, { name: string; type: string }>())
watch(found, (one) => { for (const link of one?.links ?? []) names.set(link.id, { name: link.name, type: link.end_type }) }, { immediate: true })
watch(() => form.about.filter((id) => !names.has(id)), (unknown) => { // it is of a draft, or came with the form
  for (const id of unknown) {
    names.set(id, { name: id, type: '' })
    get<ArtifactPage>(inLevel(props.level, 'artifacts', id)).then(({ artifact }) => { names.set(id, { name: artifact.name, type: artifact.type }) }).catch(() => undefined) // its id says what it is
  }
}, { immediate: true })
const abouts = computed(() => form.about.map((id) => ({ id, name: id, type: '', ...names.get(id) })))
const others = computed(() => (found.value ? found.value.links.filter((link) => !aboutOf(found.value ?? { links: [] }).includes(link)) : []))
const picked = shallowRef<{ id: string; name: string; type: string; read_only: boolean } | null>(null)
const aboutButton = useTemplateRef('aboutButton')
watch(picked, async (one) => {
  if (!one) return
  names.set(one.id, one)
  if (!form.about.includes(one.id)) form.about = [...form.about, one.id]
  await stopPicking()
})
async function stopPicking(): Promise<void> {
  picked.value = null
  picking.value = false
  await nextTick()
  aboutButton.value?.focus()
}

// -- to save it, and the rest

const box = useTemplateRef('box')
const toFirst = () => box.value?.querySelector<HTMLElement>('input')?.focus()
// the fields come after the form, which had none to give the focus to; one to look at first keeps Del for itself
watch(isOpen, (is) => { if (is && isNew && document.activeElement?.matches('dialog, body')) toFirst() }, { flush: 'post' })
/** The next one begins empty while this is added; an entry that is changed is typed on. */
const send = useDrafted<Texts>({
  level: props.level, form: `an entry ${props.id ?? ''}`, typesOn: !isNew, first: () => box.value?.querySelector<HTMLElement>('input'), close: () => { emit('done') },
  text: () => draft.text?.texts ?? null, type: (texts) => { draft.keeper?.typed({ texts: texts ?? {}, was: {} }, !texts) },
})
const making = computed(() => (send.going ? 'It is on its way' : null))
const cannot = computed(() => making.value ?? (!form.title.trim() ? 'Say what it is first' : isNew || isTyped.value ? null : 'Nothing is changed yet'))
function save(): void {
  if (send.going) return
  send.refused = null
  if (wrong.value) return void box.value?.querySelector<HTMLElement>('.wrong input')?.focus()
  const { level, then } = props
  const { keeper, text: sent } = draft
  const of = found.value
  // the very day that the form says: `tomorrow` is another one after midnight
  const day = isRead.value && reads.value && 'day' in typed.value ? { day: reads.value.day } : {}
  const body = { ...typed.value, ...day, ...(of ? { ...which.value, seen: of.edit } : {}) }
  void send.send(async (one) => {
    const saves = one.isHere() ? draft.saves() : null // else the draft is the next one's by now
    try {
      const saved = await post<Changed & Told>(inLevel(level, 'schedule', ...(of ? [of.id, 'update'] : ['create'])), { ...body, ...(saves ? { draft: saves.draft } : {}) })
      void saves?.over(true)
      changed(of ? saidOfChange(saved) : saidOfNew(saved), keeper && sent ? savedUndo(keeper, sent, saved, then) : undefined, { on: awayFrom(level, of ? 'an entry was changed.' : 'an entry was added.') })
      await then()
      if (of && draft.text && one.isHere()) await look() // it was typed on: the next save is of what the entry is now
      return true
    } catch (error) {
      const why = failureOf(error)
      void saves?.over(isNotRun(why) ? null : false).then(async (isWell) => { // the answer alone was lost
        if (!isWell) return
        tell('It was saved after all.')
        await then()
        if (one.where === 'here' && !left) emit('done')
      })
      if (why.code === 'ENTRY_CHANGED' && one.isHere()) await look()
      return why
    }
  }, { what: 'The entry', done: 'saved' })
}
async function discard(): Promise<void> {
  const goesOn = ofOtherTime.value // with the time that was picked
  if (!await draft.discard()) return
  if (ofOtherDay.value) day.value = props.on ?? null // that one was asked for
  else if (!goesOn) emit('done')
}
/** Esc keeps what is typed. The page has a line for that of a new one, and none for this one's. */
function leave(): void {
  if (!isNew && draft.text) tell(`What you typed for ${draft.called()} is kept, and not saved. Open it again to go on.`, { on: awayFrom(props.level, 'what was typed for an entry is kept, and not saved.', 'Open it again to go on.') })
  emit('done')
}
const removing = ref(false)
async function take(which: Scope | null): Promise<void> {
  const one = found.value
  removing.value = false
  if (!one) return
  if (await remove(props.change, one, which ? { on: one.on ?? undefined, ...(which === 'every' ? { every: true } : {}) } : {}, theDay.value)) emit('done')
}
async function restore(on: string, of: string): Promise<void> {
  const one = found.value
  if (!one || !await putBack(props.change, one, on, of)) return
  if (on === one.on) emit('done') // it may be on no more
  else await look()
}
const command = computed(() => (fixed.value ? null : commandOf(props.level, isNew ? null : { id: found.value?.id ?? '', ...which.value }, {
  ...typed.value, ...(isRead.value && reads.value && 'day' in typed.value ? { day: reads.value.day } : {}),
})))
async function copy(): Promise<void> {
  const { value } = command
  if (value && await attempt(() => copyText(`${start.value?.toft ?? 'toft'} ${value}`, 'the command'))) tell('Copied the command.')
}
const hasNotes = computed(() => !!found.value && !found.value.removed && (props.level === 'personal' || !isPersonals(found.value)))
const head = computed(() => (isNew ? 'New entry' : title.value || 'Entry'))
const own = computed(() => found.value?.days ?? [])
</script>

<template>
  <FormBox :title="visible(head)" class="entry-form" @cancel="leave">
    <template #title><LevelDot :personal="level === 'personal' || (!!found && isPersonals(found))" said /> {{ visible(head) }} <span class="muted small">{{ visible(labelOf(found && isPersonals(found) ? 'personal' : level)) }}</span><PagePin v-if="page && !found?.removed" :of="page" /></template>
    <template v-if="failure">
      <ErrorBox :issue="failure"><KeyButton v-if="failure.passing" act="tryAgain" small @press="look">Try again</KeyButton></ErrorBox>
      <DraftLine v-if="draft.text" :draft="draft" opens="" alone />
    </template>
    <p v-else-if="!isOpen" class="muted">Asking for the entry…</p>

    <!-- to read alone -->
    <template v-else-if="fixed && found">
      <div class="personal-note">
        <span class="grow">{{ fixed }}{{ found.removed ? ': it is in no list, and Artifacts can make it active again.' : '.' }}</span>
        <RouterLink v-if="found.removed" class="button" :to="pageIn(level, 'artifacts', found.id)">Open it in Artifacts</RouterLink>
        <RouterLink v-else-if="isPersonals(found) && level !== 'personal'" class="button" :to="pageIn('personal', 'schedule', found.id.replace(/^personal:/, ''))">Open in Personal</RouterLink>
      </div>
      <dl>
        <dt>What</dt><dd>{{ NAMES[found.kind] }}</dd>
        <dt>When</dt><dd>{{ found.when }}<template v-if="found.clock"> ({{ found.clock_at }} in {{ visible(found.clock) }})</template><template v-if="noTime(found)">, {{ noTime(found) }}</template></dd>
        <template v-if="found.repeats"><dt>Repeats</dt><dd>{{ found.repeats }}</dd></template>
        <template v-if="found.links.length"><dt>Links</dt><dd><template v-for="link in found.links" :key="link.link_id"><RouterLink :to="endOf(level, link)">{{ visible(link.name || link.id) }}</RouterLink>{{ ' ' }}</template></dd></template>
      </dl>
      <p v-for="note in found.notes" :key="note" class="small entry-note">{{ sentence(visible(note)) }}</p>
      <p v-if="found.description" class="described">{{ visible(found.description) }}</p>
    </template>

    <div v-else ref="box" class="stack">
      <DraftLine :draft="draft" opens="" open alone @gone="toFirst" />
      <KeptHere :form="send" />
      <p v-if="ofOtherDay" class="small entry-note" role="status">This is what you typed for {{ theDay }}, and did not save. Discard it to have the day you picked.</p>
      <p v-if="ofOtherTime" class="small entry-note" role="status">This is what you typed before, and did not save. Discard it to begin with {{ props.begins?.day }}{{ props.begins?.at ? ` ${props.begins.at}` : '' }}.</p>
      <label class="stack entry-field"><span class="choices-name bare">What</span>
        <input v-model="form.title" type="text" class="line" maxlength="200" placeholder="DBA team: grants review" autocomplete="one-time-code" form="nowhere">
      </label>
      <div class="row tight" role="group" aria-label="Kind">
        <KeyButton v-for="kind in KINDS" :key="kind" alike small look="chip" :current="form.kind === kind" @press="pickKind(kind)">{{ NAMES[kind] }}</KeyButton>
        <span class="muted small">{{ MEANS[form.kind] }}</span>
      </div>
      <div class="row entry-when">
        <label class="stack entry-field" :class="{ wrong: wrongAt('day') }"><span class="choices-name bare">Day</span>
          <input v-model="form.day" type="text" class="line" maxlength="40" placeholder="23 Dec, fri, tomorrow" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!wrongAt('day')">
        </label>
        <label v-if="!form.all_day" class="stack entry-field is-short" :class="{ wrong: wrongAt('at') }"><span class="choices-name bare">At</span>
          <input v-model="form.at" type="text" class="line" maxlength="20" placeholder="14:30" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!wrongAt('at')">
        </label>
        <label v-if="form.kind !== 'deadline'" class="stack entry-field is-short" :class="{ wrong: wrongAt('length') }"><span class="choices-name bare">Length</span>
          <input v-model="form.length" type="text" class="line" maxlength="20" :placeholder="form.all_day ? '1 day' : '45 min'" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!wrongAt('length')">
        </label>
        <label class="check entry-whole"><input type="checkbox" :checked="form.all_day" @change="wholeDays(($event.target as HTMLInputElement).checked)">all day</label>
      </div>
      <label v-if="form.kind !== 'deadline'" class="check entry-free"><input v-model="form.free" type="checkbox">takes no time <span class="muted small">a birthday, say: the free hours pass over it</span></label>
      <div class="small" role="status">
        <div v-if="wrong" class="problem"><SaidWords :text="[wrong.message, wrong.hint].filter(Boolean).join('. ')" /></div>
        <template v-else-if="reads">
          <b class="entry-reads" :class="{ 'is-old': !isRead }">{{ reads.when }}</b><template v-if="reads.clock"> ({{ reads.clock_at }} in {{ visible(reads.clock) }}, which it goes by)</template>
          <span v-if="clash" class="entry-clash"> At the same time as {{ clash }}.</span>
          <div v-for="note in [...reads.notes, ...reads.stays]" :key="note" class="entry-note">{{ sentence(visible(note)) }}</div>
        </template>
      </div>
      <ErrorBox v-if="readFailed" :issue="readFailed" />
      <RepeatField :level="level" :rule="form.repeat || null" :coming="reads?.coming ?? []" :due="reads?.day ?? found?.day ?? null" :today="today" :fixed="null" :making="null" :keep="repeats" note="" />
      <div v-if="own.length" class="stack entry-own">
        <span class="choices-name bare">Days of their own</span>
        <div v-for="one in own" :key="one.on" class="row">
          <span class="grow">{{ one.what === 'removed' ? `${shortDay(one.day, today)}: taken out` : `${one.when}${one.title ? `, “${visible(one.title)}”` : ''}: changed by itself` }}<span v-if="!one.in_series" class="muted"> (the series falls on it no more)</span></span>
          <KeyButton alike small :unavailable="!one.in_series ? `The series falls on that day no more${one.what === 'removed' ? '' : ': open it from its week to change or remove it'}` : isTyped ? 'Save or discard what you typed first' : null" @press="restore(one.on, shortDay(one.day, today))">Make it like the others<span class="hidden">, {{ near(one.day, today) }}</span></KeyButton>
        </div>
      </div>
      <div class="stack" role="group" aria-label="About">
        <span class="choices-name bare">About</span>
        <div v-for="about in abouts" :key="about.id" class="row">
          <RouterLink class="grow" :to="openIn(level, { ...about, type: about.type || null, status: 'active', kind: null })">{{ visible(about.name) }}</RouterLink>
          <span class="muted small">{{ visible(about.type) }}</span>
          <KeyButton alike small @press="form.about = form.about.filter((one) => one !== about.id)">Take it off <span class="hidden">{{ visible(about.name) }}</span></KeyButton>
        </div>
        <div v-for="link in others" :key="link.link_id" class="row"><RouterLink class="grow" :to="endOf(level, link)">{{ visible(link.name || link.id) }}</RouterLink><span class="muted small">{{ visible(link.type) }}, {{ visible(link.end_type) }}</span></div>
        <OwnKeys v-if="picking"><div class="row"><ArtifactPicker v-model="picked" :level="level" label="A task, a document or an initiative, by part of its name" :except="found?.id ?? ''" /><KeyButton act="cancel" small @press="stopPicking">Leave it</KeyButton></div></OwnKeys>
        <div v-else><KeyButton ref="aboutButton" alike small @press="picking = true">Link something…</KeyButton></div>
      </div>
      <label class="stack entry-field"><span class="choices-name bare">Description</span>
        <textarea v-model="form.description" rows="3" maxlength="100000" placeholder="What to bring, the link to the call" autocomplete="one-time-code" form="nowhere" />
      </label>
      <div v-if="isSeries" class="row entry-scope">
        <span>{{ found?.repeats ? `It repeats ${found.repeats}` : 'It repeats no more, and is on other days too' }}. Change</span>
        <div class="segments" role="group" aria-label="Which ones">
          <KeyButton alike look="segment" :current="scope === 'one'" :unavailable="ofAll" @press="chosen = 'one'">only {{ theDay }}</KeyButton>
          <KeyButton alike look="segment" :current="scope === 'every'" @press="chosen = 'every'">every one</KeyButton>
        </div>
      </div>
      <div v-if="isNew || isTyped" class="row entry-command">
        <code class="grow">{{ command === null ? 'What you typed can’t be one command: it has more than one line, or quotes of both kinds.' : visible(`${start?.toft ?? 'toft'} ${command}`) }}</code>
        <KeyButton act="copyCall" small :unavailable="command === null ? 'It is no one command' : form.title.trim() ? null : 'Say what it is first'" @press="copy">Copy as command</KeyButton>
      </div>
      <ErrorBox v-if="send.refused" :issue="send.refused"><p v-if="send.refused.code === 'ENTRY_CHANGED'" class="small">The form shows it as it is now, with what you typed. Save it again to keep yours.</p></ErrorBox>
      <WhichOnes v-if="removing" over :title="`Remove ${title ? quoted(found!) : 'it'}?`" :only="`Only ${theDay}`" keep="Keep it" danger @keep="removing = false" @pick="take">{{ saidOfSeries(found!) }}</WhichOnes>
    </div>

    <div v-if="found?.join || hasNotes" class="row">
      <span class="grow small entry-join"><template v-if="found?.join">It is joined at <code>{{ visible(found.join) }}</code></template></span>
      <KeyButton v-if="found?.join" act="join" @press="emit('join', found.join)">Join</KeyButton>
      <KeyButton v-if="found && hasNotes" act="intoNotes" :unavailable="found.document ? null : fixed" @press="emit('notes', found)">{{ found.document ? 'Open its notes' : 'Make notes' }}</KeyButton>
    </div>
    <div v-if="isOpen && !fixed" class="muted small"><KeptLine v-if="draft.keeper && draft.text" :state="draft.keeper.state" esc /><template v-else>Esc keeps what you typed, and closes this.</template></div>
    <div class="row entry-last">
      <KeyButton v-if="found && !fixed" act="remove" look="danger" :unavailable="making" @press="isSeries && found.on ? (removing = true) : take(isSeries ? 'every' : null)">Remove</KeyButton>
      <span class="grow" />
      <KeyButton v-if="draft.text && isOpen && !fixed" act="discard" @press="discard">Discard</KeyButton>
      <KeyButton v-if="picking" alike data-way-out @press="leave">Close</KeyButton>
      <KeyButton v-else act="cancel" @press="leave">Close</KeyButton>
      <KeyButton v-if="isOpen && !fixed" act="doIt" look="main" :unavailable="cannot" @press="save">{{ isNew ? 'Add it' : 'Save' }}</KeyButton>
    </div>
  </FormBox>
</template>
