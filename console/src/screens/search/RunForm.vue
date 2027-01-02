<script setup lang="ts">
// The form of a call, made of its operation's typed params, and what came of the call. Nothing is
// started until every value is valid, and what deletes or replaces something asks first. A call
// that is made again (`isMade`) has what was kept of it filled in, and sends only what was
// changed or given again. In a dialog (`inBox`) it says `started`, and what comes of the call is for
// whoever opened it. A page may add what else it does with a filled-in form (its slots).
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { Failure, failureOf, get, inLevel } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ValueTable from '../../components/ValueTable.vue'
import KeptHere from '../../components/KeptHere.vue'
import type { Saving } from '../../drafts'
import { focusFrom } from '../../focus'
import { calledBy, type Sent, useForm } from '../../forms'
import { butFor, isSame, placeOf, type Unkept } from '../../keptforms'
import { atOnce, saw, turn, useClaim } from '../../following'
import { notActive } from '../../levels'
import { usePoll } from '../../poll'
import { isNotRun } from '../../sending'
import { saidOf, visible } from '../../text'
import { useKept } from '../../visits'
import { heard, watched, watchOver } from '../storage/backups'
import CallResult from './CallResult.vue'
import { useDays } from './days'
import DaysSaid from './DaysSaid.vue'
import {
  about, type Begun, changes, DRY_RUN, type Dropped, edited, emptyValues, type Field, type Form, given, isDry, isMade, keepable, type Made,
  nothing, postForm, type Problem, shownOf, type Started, type Values,
} from './form'
import FormField from './FormField.vue'
import { type Left, useLeft } from './left'
import { awaited, failureIn, type Goes } from './started'

const props = defineProps<{
  level: string
  form: Form | Made
  /** What starts it, by its address in the level: `['commands', 'storage.list', 'start']`. */
  at: string[]
  inBox?: boolean
  /** For a dialog: goes on with the call that was started, `save` of whose draft it is. What came of it closes
   * the form, or not; `after` is done after that. `one` tells whether its reader still waits there. */
  starts?: (id: string, save: Saving | null, one: Sent) => Goes | Promise<Goes>
  /** Which of the forms that a dialog has for the same call, when it has more than one: what is typed in one is
   * none of the other's. */
  way?: string
  /** What a dialog is called, for a notice of what was typed in it. */
  title?: string
  /** What a first try to start it said. */
  found?: Problem[]
  /** What is wrong with it that the call of a dialog said, once it ran. */
  wrong?: Problem[]
  /** Where a dialog keeps what is typed in it, for who opens it again; without it, as every small form does. */
  keeps?: Left
  /** What is filled in when it opens; `fixed`: it stays so, and does not show. */
  filled?: Values
  /** What goes with the call as it is: the form has no field for it. */
  sent?: Record<string, string>
  /** What it loses is brought back by the page's own Undo: it is not asked about first. */
  undone?: boolean
  /** The optional params that show at once; the others wait under Options. */
  shown?: string[]
  fixed?: boolean
  /** What is filled in is what there is: only what is changed goes with the call. */
  edits?: boolean
  /** The values once one of them (`changed`) is another, for one that goes with it, such as a file's
   * ending with its format. */
  follows?: (now: Values, changed: string) => Values
  /** What its button says, for `Run`. */
  does?: string
  /** For a page whose fields are not the operation's params: what is typed as the call takes it, and
   * what of it is wrong before anything is sent. */
  sends?: (typed: Record<string, unknown>) => Record<string, unknown>
  wrongIn?: (typed: Record<string, unknown>) => Problem[]
  /** Where such a page says a problem that the server has at a param of the operation. */
  placed?: (problem: Problem) => Problem
}>()
/** `cancel`: the dialog can go. `went`: history has the run of a call, or the call ended.
 * `typed`: what is filled in now, with nothing that is hidden or not kept. */
const emit = defineEmits<{ cancel: []; went: []; typed: [now: Record<string, unknown>] }>()
/** What else may be done with what is typed: `typed` gives it, with nothing that is hidden or not
 * kept, and `show` says on its field what is wrong with it. */
type Filled = { typed: () => Record<string, unknown>; show: (found: Problem[]) => Promise<void> }
defineSlots<{ command?: (form: Filled) => unknown; acts?: (form: Filled) => unknown }>()
const operation = computed(() => props.form.name)
const made = computed(() => (isMade(props.form) ? props.form : null))
const dropped = computed((): Dropped[] => made.value?.again ?? [])
const droppedOf = (field: Field) => dropped.value.find((one) => one.field === field.name)

// a button makes a dry run, but of one that was kept the form says so, and can say no
const wasDry = computed(() => isDry(props.form))
const fields = computed(() => props.form.fields.filter(({ name }) => (name !== DRY_RUN || wasDry.value) && !(name in (props.sent ?? {}))))
const shows = (field: Field) => field.asked || !!props.shown?.includes(field.name) || !!droppedOf(field) || field.name in (made.value?.values ?? {})
const stoodIn = (field: Field, now: Values) => !!field.stood_in_by?.some((name) => now[name])
const changeable = computed(() => fields.value.filter((field) => !(props.fixed && props.filled?.[field.name]) && !stoodIn(field, values.value)))
const first = computed(() => changeable.value.filter(shows))
const namesOf = computed(() => Object.fromEntries(fields.value.map(({ name }) => [name, name.replaceAll('_', ' ')])))
const others = computed(() => changeable.value.filter((field) => !shows(field)))

// what is typed; what is typed hidden, or not kept by run history, is not kept for a reader who comes back
const before = () => ({ ...emptyValues(props.form.fields), ...props.filled, ...made.value?.values })
const asKept = (all: Values) => keepable(fields.value, all, dropped.value)
const unkept = (): Record<string, Unkept> => Object.fromEntries(fields.value.filter((field) => field.secret || droppedOf(field)).map(({ secret, name }) => [name, secret ? 'hidden' : 'history']))
/** In a dialog, a form as every other. */
const small = props.inBox ? useForm<Values>({
  level: props.level, form: JSON.stringify(props.at), of: JSON.stringify([props.filled ?? {}, props.sent ?? {}, props.way ?? '']), name: calledBy(props.title ?? operation.value),
  begins: before, unkept,
  store: props.keeps && { ...props.keeps, keep: (now) => { props.keeps?.keep(asKept(now)) } }, typesOn: props.edits, close: () => { emit('cancel') },
  first: () => box.value?.querySelector<HTMLElement>('.param :is(input:not([type=checkbox], [type=radio]), textarea)'),
}) : null
// on a page of its own, whose calls show under it: it stays as it is
const left = small ? null : useLeft(props.level, props.at, made.value?.saved_at)
const kept = shallowRef<Values>(left?.now() ?? {})
const place = left && placeOf(left.at)
const lacks = place?.lacks() ?? [] // what was typed when it was left, and is not kept
if (!small) useKept(`form ${made.value?.saved_at ?? ''}`, kept) // this visit's own: a form may be open twice
const onPage = ref<Values>({ ...before(), ...kept.value })
const values = small ? computed<Values>({ get: () => small.now, set: (now) => { Object.assign(small.now, now) } }) : onPage
const asIs = () => JSON.stringify(asKept(before()))
const asLeft = ref(Object.keys(kept.value).length > 0 && JSON.stringify(kept.value) !== asIs())
if (left) {
  watch(onPage, (now) => {
    kept.value = asKept(now)
    if (JSON.stringify(kept.value) === asIs()) left.drop()
    else left.keep(kept.value)
  }, { deep: true })
}
function startOver(): void {
  values.value = before()
  again.value = {}
  asLeft.value = false
  asks.value = null
  problems.value = []
  box.value?.querySelector<HTMLElement>('input, select, textarea')?.focus() // its button is gone
}
watch(() => small?.turn, () => { // it shows another one
  again.value = {}
  asks.value = null
  problems.value = []
  if (held.value.length) more.value = true
  emit('typed', open())
})
const again = ref<Record<string, string>>({})
const opened = before() // what there is may change under the form: that is not its reader's doing
const its = () => (props.edits ? edited(fields.value, small?.was ?? opened, values.value) : given(fields.value, values.value))
const typedNow = () => (made.value ? changes(made.value, values.value) : its())
const params = () => ({ ...(props.sends?.(typedNow()) ?? typedNow()), ...props.sent })
/** What the names of a field may depend on: they are asked for by an address, so nothing that is
 * hidden or not kept. */
const open = () => given(fields.value.filter((field) => !field.secret && !droppedOf(field)), values.value)

const { days, old, moved, failed, settle, change } = useDays(props.level, props.at, () => (props.form.dated ? params() : null), () => made.value?.saved_at)

const problems = ref<Problem[]>([])
const problemOf = (field: Field) => problems.value.find((problem) => problem.field === field.name)
const elsewhere = computed(() => problems.value.filter((problem) => !fields.value.some((field) => field.name === problem.field)))
const box = useTemplateRef('box')
/** What is filled in under Options: it runs with the rest, so it is seen, or said while they are closed. */
const held = computed(() => Object.entries(shownOf(others.value, given(others.value, values.value)))
  .map(([name, value]) => `${name} is ${saidOf(value)}`))
const more = ref(held.value.length > 0)
/** Say each problem on its field, and take the reader to the first: not from a field that is typed
 * in, when nobody pressed for it (`later`). */
async function show(found: Problem[], later = false): Promise<void> {
  problems.value = found
  if (!found.length) return
  if (found.some((problem) => others.value.some((field) => field.name === problem.field))) more.value = true
  await nextTick()
  if (later && document.activeElement?.matches('input, select, textarea')) return
  box.value?.querySelector('.param.wrong')?.querySelector<HTMLElement>('input, select, textarea')?.focus()
}
/** Of what is `found` wrong with what was filled in, what is still there: a value that its reader typed and left
 * is another one, of which nothing is said yet. */
const ofFilled = (found: readonly Problem[] = []) => found.filter(({ field }) => JSON.stringify(values.value[field]) === JSON.stringify(opened[field]))
if (props.found?.length) void show(ofFilled(props.found))
else void show(ofFilled(made.value?.wrong ?? []), true)
watch(() => props.wrong, (found) => { if (found?.length) void show(found) })
/** What is filled in is what its reader typed before, and not what the call or the page has. */
const isKept = computed(() => !!small?.isBack && small.isTyped)
defineExpose({ isKept })
onMounted(() => { // a dialog that opens with the form takes the focus after this
  if (small?.isBack) emit('typed', open()) // what stands over the form is of that
  const find = (among: string) => box.value?.querySelector<HTMLElement>(`${among} :is(input, textarea, select)`)
  focusFrom(find('.param.wrong') ?? find('.param'))
})
/** A change of the form takes a question back: what is confirmed is what the form shows. */
function changed(field: Field): void {
  asks.value = null
  problems.value = problems.value.filter((problem) => problem.field !== field.name)
}
function set(field: Field, value: Values[string]): void {
  const now = { ...values.value, [field.name]: value }
  values.value = props.follows?.(now, field.name) ?? now
  for (const gone of fields.value.filter((one) => stoodIn(one, values.value))) { // nobody sees it any more
    values.value[gone.name] = nothing(gone)
    again.value[gone.name] = ''
    changed(gone)
  }
  changed(field)
  emit('typed', open())
}
function setAgain(field: Field, value: string): void {
  again.value[field.name] = value
  changed(field)
}

// one press is one call: the same `once` starts nothing twice, and the button rests a moment
// after a call, as the second click of two comes after the first was answered
const REST = 700
const starting = ref(false)
const isStarted = ref(false) // the call of a dialog that stays goes on
const resting = ref(false)
let rest: number | undefined
onBeforeUnmount(() => {
  clearTimeout(rest)
  place?.left([...new Set(Object.entries(unkept()).filter(([name]) => !isSame(values.value[name], opened[name])).map(([, why]) => why))])
})
/** The key of the call that is asked for: a press after an answer that got lost asks for the same
 * one, and other params, or other days of its date words, for another. */
let asking = { of: '', once: '' }
const refused = shallowRef<Failure | null>(null)
/** `more`: it was said yes to once already, and is asked again. */
const asks = shallowRef<{ sentences: string[]; params: Record<string, unknown>; about: ReturnType<typeof about>; more: boolean } | null>(null)
const call = shallowRef<string | null>(null)
const started = shallowRef<Started | null>(null)
if (!props.inBox) {
  useKept('call', call)
  useKept('started', started)
}
/** The console does not know the call any more: it was started again, or many ended since. */
const forgotten = computed((): boolean => lost.value?.code === 'STARTED_NOT_FOUND')
/** What its result shows: what was heard last, here or for the note above every page. */
const heardLast = computed(() => watched(props.level, call.value) ?? started.value)
const running = computed((): boolean => !!call.value && !started.value?.ended && !forgotten.value)

async function run(dry = false): Promise<void> {
  if (busy.value) return
  const twice = fields.value.filter((field) => field.confirm && values.value[field.name] !== (again.value[field.name] ?? ''))
  if (twice.length) {
    return show(twice.map(({ name }) => ({ field: name, message: 'the two are not the same', hint: 'Type it again, twice.' })))
  }
  const wrong = props.wrongIn?.(typedNow()) ?? []
  if (wrong.length) return show(wrong)
  await go({ ...params(), ...(dry ? { [DRY_RUN]: true } : {}) })
}
/** Start it: in a dialog as every form is sent. */
async function go(what: Record<string, unknown>, confirmed?: string[]): Promise<void> {
  asks.value = null
  if (!small) return void await begin(what, confirmed)
  let after: Goes['after']
  let found: Problem[] = []
  const [title, does] = [visible(props.title ?? operation.value), 'done']
  isStarted.value = false
  await small.send(async (one) => {
    const said = await begin(what, confirmed, one)
    found = said.found ?? []
    after = said.after
    return said.came
  }, { what: `“${title}”`, done: does })
  after?.()
  if (found.length) await show(found)
}
/** `one`: where a dialog's reader is by then. What it gives says why it was not started to who is not there. */
async function begin(what: Record<string, unknown>, confirmed?: string[], one?: Sent): Promise<Goes & { found?: Problem[] }> {
  starting.value = true
  refused.value = null
  const isHere = () => !one || one.isHere()
  const NOT = { came: false }
  const of = JSON.stringify(what)
  // what is typed now, and nothing that is typed while the server is asked; the draft may be the next one's by now
  const save = isHere() ? props.keeps?.saves?.() ?? null : null
  try {
    const said = await settle(what)
    const key = JSON.stringify([what, said?.dates.length ? said : null])
    if (key !== asking.of) asking = { of: key, once: crypto.randomUUID() }
    const begun = await postForm<Begun>(operation.value, inLevel(props.level, ...props.at), { params: what, once: asking.once, confirmed, saved_at: made.value?.saved_at ?? undefined, days: said, draft: save?.draft })
    if (save && !begun.started) void save.over(false)
    if (begun.asks.length && props.undone && !confirmed) return await begin(what, begun.asks, one)
    const found = props.placed ? begun.problems.map(props.placed) : begun.problems
    if (!isHere() && !begun.started) {
      const [first] = found
      const message = first ? `${first.field}: ${first.message}` : begun.asks.join(' ') || 'its days are others by now'
      return { came: new Failure({ code: 'NOT_STARTED', message, hint: first?.hint ?? 'Run it from its form, which asks first.', level: props.level }) }
    }
    if (begun.days) {
      change(what, begun.days)
      pauseAfter() // the second click of two has not read them
      return NOT
    }
    if (!one) await show(found)
    const still = JSON.stringify({ ...params(), ...(what[DRY_RUN] ? { [DRY_RUN]: true } : {}) }) === of // it may have been changed meanwhile
    if (begun.asks.length && still) {
      asks.value = { sentences: begun.asks, params: what, about: about(props.form.fields, { ...given(fields.value, values.value), ...props.sent }), more: !!confirmed }
    }
    if (begun.started) {
      if (isHere()) {
        asking = { of: '', once: '' }
        isStarted.value = true
        forgetSecrets()
      }
      if (one) return await props.starts?.(begun.started, save, one) ?? { came: true }
      left?.sent?.()
      started.value = null
      call.value = begun.started
      awaited.add(inLevel(props.level, 'started', begun.started))
      const dry = what[DRY_RUN] || (wasDry.value && values.value[DRY_RUN]) // what is kept as it was is not sent
      if (!dry) void watchOver(props.level, operation.value, begun.started)
      ran = dry ? null : JSON.stringify(kept.value)
      pauseAfter()
    }
    return { came: false, found }
  } catch (error) {
    const why = failureOf(error)
    void save?.over(isNotRun(why) ? null : false) // it may have been started: then only the answer is lost
    if (one) return { came: why }
    refused.value = why
    return NOT
  } finally {
    starting.value = false
  }
}
function pauseAfter(): void {
  resting.value = true
  rest = window.setTimeout(() => { resting.value = false }, REST)
}
/** What the call that goes on was started with: once it ended well, it needs no keeping for later. */
let ran: string | null = null
function forgetSecrets(): void {
  const secret = fields.value.filter((field) => field.secret)
  if (!secret.length) return
  if (small) small.forgetHidden()
  else values.value = { ...values.value, ...Object.fromEntries(secret.map((field) => [field.name, nothing(field)])) }
  again.value = {}
}
const busy = computed(() => {
  if (small ? small.going : starting.value) return small && isStarted.value ? 'It is on its way' : 'It is being started'
  if (asks.value) return 'Say first whether to run it'
  if (props.edits && !Object.keys(its()).length) return 'Nothing is changed yet'
  if (running.value) return lost.value ? 'Its last call may still run: asking for it again' : `${operation.value} is running`
  return resting.value ? moved.value ? 'Its days are new: read them first' : 'It was just started' : null
})
const cannot = computed(() => (props.form.tier === 'S0' ? null : notActive(props.level)) ?? busy.value)

useClaim(() => call.value)
const { failure: lost } = usePoll<Started | null>({
  ask: (signal) => (call.value && !started.value?.ended // that of a promote is given once
    ? get<Started>(inLevel(props.level, 'started', call.value), {}, signal)
    : Promise.resolve(started.value)),
  got: (answer) => {
    if (!answer) return
    const before = started.value
    started.value = answer
    if (call.value) {
      heard(props.level, call.value, answer)
      if (answer.ended) awaited.delete(inLevel(props.level, 'started', call.value))
      if (answer.ended && !before?.ended) saw(call.value)
    }
    if (answer.run_id !== (before?.run_id ?? null) || answer.ended !== !!before?.ended) emit('went')
    if (answer.ended && !failureIn(answer) && ran === JSON.stringify(kept.value)) left?.drop()
    if (answer.ended) void show((answer.errors ?? []).flatMap(({ field, message, hint }) => (field ? [{ field, message, hint: hint ?? null }] : [])), true)
  },
  every: (): number | null => (running.value ? 1000 : null),
  turn: () => (running.value ? started.value ? turn() : atOnce() : undefined),
  soon: () => running.value, // it ends any moment, however long the level took to say so
  key: () => call.value,
  own: 'all',
})
</script>

<template>
  <div :class="{ stack: !inBox }">
    <div ref="box" class="run-form" :class="{ card: !inBox }" role="group" aria-label="Params">
      <h2 v-if="!inBox">Params</h2>
      <KeptHere v-if="small" :form="small" :names="namesOf" :drafted="keeps?.isDraft" />
      <p v-if="asLeft" class="small">
        Filled in as you left it{{ butFor(lacks) }}{{ lacks.length ? ': type that again' : '' }}.
        <KeyButton alike small @press="startOver">{{ made ? 'As it was saved' : Object.keys(filled ?? {}).length ? 'Start over' : 'Empty the form' }}</KeyButton>
      </p>
      <p v-if="made?.added.length" class="muted small">
        New since then, with its default unless you give another: <code>{{ visible(made.added.join(', ')) }}</code>.
      </p>
      <p v-if="wasDry && values[DRY_RUN]" class="small">Kept as a dry run: it says what it would do, and does nothing. Take <code>dry_run</code> away for a real one.</p>
      <p v-if="!fields.length && !inBox" class="muted">It takes none.</p>
      <FormField
        v-for="field in first" :key="field.name" :level="level" :operation="operation" :field="field" :problem="problemOf(field)" :dropped="droppedOf(field)" :given="open"
        :model-value="values[field.name] ?? nothing(field)" :again="again[field.name] ?? ''" @update:model-value="set(field, $event)" @update:again="setAgain(field, $event)"
      />
      <template v-if="others.length">
        <div class="row"><KeyButton v-if="first.length" act="options" small :on="more" @press="more = !more">Options ({{ others.length }})</KeyButton>
          <span v-if="held.length && !more && first.length" class="held small">{{ visible(held.join(' · ')) }}</span></div>
        <template v-if="more || !first.length">
          <FormField
            v-for="field in others" :key="field.name" :level="level" :operation="operation" :field="field" :problem="problemOf(field)" :given="open"
            :model-value="values[field.name] ?? nothing(field)" :again="again[field.name] ?? ''" @update:model-value="set(field, $event)" @update:again="setAgain(field, $event)"
          />
        </template>
      </template>
      <ErrorBox v-for="problem in elsewhere" :key="problem.field + problem.message" :issue="{ code: 'INVALID_PARAMS', message: problem.message, hint: problem.hint }" />
      <ErrorBox v-if="small?.refused ?? refused" :issue="(small?.refused ?? refused) as Failure" />
      <p v-if="!inBox && fields.length" class="muted small">A field left empty has its default, as in the command line; two quote marks, <code>''</code>, are an empty text, and Shift+Enter gives a text another line.</p>
      <slot name="command" :typed="open" :show="show"><code v-if="!inBox" class="muted">{{ visible(form.usage) }}</code></slot>
      <DaysSaid v-if="form.dated" :days="days" :old="old" :moved="moved" :failed="failed" :does="does ?? 'Run'" />
      <div class="row" :class="{ ends: inBox }">
        <KeyButton v-if="inBox" act="cancel" @press="emit('cancel')">{{ keeps?.isDraft ? 'Close' : 'Cancel' }}</KeyButton>
        <KeyButton act="doIt" look="main" :unavailable="cannot" @press="run()">{{ does ?? 'Run' }}</KeyButton>
        <KeyButton v-if="form.dry_run && !inBox && !wasDry" act="dryRun" :unavailable="cannot" @press="run(true)">Dry run</KeyButton>
        <slot name="acts" :typed="open" :show="show" />
        <span v-if="form.dry_run && !inBox && !wasDry" class="muted small">A dry run says what it would do, and does nothing.</span>
      </div>
      <ConfirmBox v-if="asks" danger :title="`Run ${visible(operation + asks.about.on)}?`" keep="Don’t run it" :does="asks.more ? 'Yes, run it' : 'Run it'" :by="asks.more ? 'yes' : 'confirm'" @keep="asks = null" @act="asks && go(asks.params, asks.sentences)">
        <span v-for="sentence in asks.sentences" :key="sentence">{{ visible(sentence) }}</span>
        <ValueTable v-if="Object.keys(asks.about.all).length" :values="asks.about.all" />
      </ConfirmBox>
    </div>
    <CallResult v-if="!inBox && call" :level="level" :operation="operation" :started="heardLast" :lost="lost" />
  </div>
</template>
