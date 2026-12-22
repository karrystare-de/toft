<script setup lang="ts">
// The run form of an operation, made of its typed params, and what came of the call. Nothing is
// started until every value is valid, and what deletes or replaces something asks first.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { type Failure, failureOf, get, inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { labelOf, pageIn, start as console_ } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import CallResult from './CallResult.vue'
import { type Begun, DRY_RUN, emptyValues, type Field, type Form, given, keepable, nothing, type Problem, type Started, type Values } from './form'
import FormField from './FormField.vue'

const props = defineProps<{ level: string; operation: string }>()
const form = shallowRef<Form | null>(null)
const { failure } = usePoll<Form>({
  ask: (signal) => get(inLevel(props.level, 'commands', props.operation), {}, signal),
  got: (answer) => {
    form.value = answer
    values.value = { ...emptyValues(answer.fields), ...values.value }
  },
  every: () => null,
  own: true,
})
useTitle(() => props.operation)

const fields = computed(() => (form.value?.fields ?? []).filter((field) => field.name !== DRY_RUN))
const first = computed(() => fields.value.filter((field) => field.asked))
const others = computed(() => fields.value.filter((field) => !field.asked))

// what is typed; what is typed hidden is not kept for a reader who comes back
const values = ref<Values>({})
const kept = shallowRef<Values>({})
useKept('form', kept)
values.value = { ...kept.value }
watch(values, (now) => { kept.value = keepable(fields.value, now) }, { deep: true })
const again = ref<Record<string, string>>({})
const empty = ref(new Set<string>())
const params = () => given(fields.value, values.value, empty.value)
/** What the names of a field may depend on: they are asked for by an address, so no secret. */
const open = () => given(fields.value.filter((field) => !field.secret), values.value, empty.value)

const problems = ref<Problem[]>([])
const problemOf = (field: Field) => problems.value.find((problem) => problem.field === field.name)
const elsewhere = computed(() => problems.value.filter((problem) => !fields.value.some((field) => field.name === problem.field)))
const box = useTemplateRef('box')
const more = ref(false)
async function show(found: Problem[]): Promise<void> {
  problems.value = found
  if (found.some((problem) => others.value.some((field) => field.name === problem.field))) more.value = true
  await nextTick()
  box.value?.querySelector('.param.wrong')?.querySelector<HTMLElement>('input, select, textarea')?.focus()
}
function set(field: Field, value: Values[string]): void {
  values.value = { ...values.value, [field.name]: value }
  problems.value = problems.value.filter((problem) => problem.field !== field.name)
  empty.value.delete(field.name)
}
function setAgain(field: Field, value: string): void {
  again.value[field.name] = value
  problems.value = problems.value.filter((problem) => problem.field !== field.name)
}
function giveEmpty(field: Field): void {
  empty.value.add(field.name)
  problems.value = problems.value.filter((problem) => problem.field !== field.name)
}

// one press is one call: the same `once` starts nothing twice, and the button rests a moment
// after a call, as the second click of two comes after the first was answered
const REST = 700
const starting = ref(false)
const resting = ref(false)
let rest: number | undefined
onBeforeUnmount(() => clearTimeout(rest))
/** The key of the call that is asked for: a press after an answer that got lost asks for the same
 * one, and other params for another. */
let asking = { of: '', once: '' }
const refused = shallowRef<Failure | null>(null)
const asks = shallowRef<{ sentences: string[]; params: Record<string, unknown> } | null>(null)
const call = shallowRef<string | null>(null)
useKept('call', call)
const started = shallowRef<Started | null>(null)
useKept('started', started)
const running = computed(() => !!call.value && !started.value?.ended)

async function run(dry = false): Promise<void> {
  if (busy.value) return
  const twice = fields.value.filter((field) => field.confirm && values.value[field.name] !== (again.value[field.name] ?? ''))
  if (twice.length) {
    return show(twice.map(({ name }) => ({ field: name, message: 'the two are not the same', hint: 'Type it again, twice.' })))
  }
  await begin({ ...params(), ...(dry ? { [DRY_RUN]: true } : {}) })
}
async function begin(what: Record<string, unknown>, confirmed?: string[]): Promise<void> {
  asks.value = null
  starting.value = true
  refused.value = null
  const of = JSON.stringify(what)
  if (of !== asking.of) asking = { of, once: crypto.randomUUID() }
  try {
    const begun = await post<Begun>(
      inLevel(props.level, 'commands', props.operation, 'start'), { params: what, once: asking.once, confirmed },
    )
    await show(begun.problems)
    if (begun.asks.length) asks.value = { sentences: begun.asks, params: what }
    if (begun.started) {
      asking = { of: '', once: '' }
      started.value = null
      call.value = begun.started
      forgetSecrets()
      resting.value = true
      rest = window.setTimeout(() => { resting.value = false }, REST)
    }
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    starting.value = false
  }
}
function forgetSecrets(): void {
  const secret = fields.value.filter((field) => field.secret)
  if (!secret.length) return
  values.value = { ...values.value, ...Object.fromEntries(secret.map((field) => [field.name, nothing(field)])) }
  again.value = {}
}
const busy = computed(() => {
  if (starting.value) return 'It is being started'
  if (asks.value) return 'Say first whether to run it'
  if (running.value) return `${props.operation} is running`
  return resting.value ? 'It was just started' : null
})
const cannot = computed(() => {
  const status = console_.value?.levels.find((one) => one.name === props.level)?.status
  return status && status !== 'active' && form.value?.tier !== 'S0' ? `${visible(labelOf(props.level))} is ${status}: nothing in it can be changed` : busy.value
})

const { failure: lost } = usePoll<Started | null>({
  ask: (signal) => (call.value ? get<Started>(inLevel(props.level, 'started', call.value), {}, signal) : Promise.resolve(null)),
  got: (answer) => {
    if (!answer) return
    started.value = answer
    if (answer.ended) void show((answer.errors ?? []).flatMap(({ field, message, hint }) => (field ? [{ field, message, hint: hint ?? null }] : [])))
  },
  every: () => (running.value ? 700 : null),
  key: () => call.value,
  own: true,
})
const TIERS: Record<string, string> = { S0: 'only reads', S1: 'changes something', S2: 'may lose something' }
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'search')">Search and commands</RouterLink><span>›</span><span>Operation</span>
    </div>
    <h1 class="mono">{{ visible(operation) }}</h1>
    <ErrorBox v-if="failure" :issue="failure" />
    <template v-if="form">
      <div class="row">
        <span class="pill" :class="form.tier === 'S2' ? 'is-failed' : 'is-quiet'">{{ TIERS[form.tier] ?? form.tier }}</span>
        <span class="muted">{{ form.in === 'runtime' ? 'Starts a job in a runtime' : 'Runs in main' }}, in {{ visible(labelOf(level)) }}.</span>
      </div>
      <p>{{ visible(form.help) }}</p>
      <details v-if="form.about" class="about"><summary>More about it</summary><p class="described">{{ visible(form.about) }}</p></details>
      <div class="cards">
        <div ref="box" class="card double run-form" role="group" aria-label="Params">
          <h2>Params</h2>
          <p v-if="!fields.length" class="muted">It takes none.</p>
          <FormField
            v-for="field in first" :key="field.name" :level="level" :operation="operation" :field="field" :problem="problemOf(field)" :given="open"
            :model-value="values[field.name] ?? nothing(field)" :again="again[field.name] ?? ''" @update:model-value="set(field, $event)" @update:again="setAgain(field, $event)" @empty="giveEmpty(field)"
          />
          <template v-if="others.length">
            <div><KeyButton v-if="first.length" keys="Alt+O" small :on="more" @press="more = !more">Options ({{ others.length }})</KeyButton></div>
            <template v-if="more || !first.length">
              <FormField
                v-for="field in others" :key="field.name" :level="level" :operation="operation" :field="field" :problem="problemOf(field)" :given="open"
                :model-value="values[field.name] ?? nothing(field)" :again="again[field.name] ?? ''" @update:model-value="set(field, $event)" @update:again="setAgain(field, $event)" @empty="giveEmpty(field)"
              />
            </template>
          </template>
          <ErrorBox v-for="problem in elsewhere" :key="problem.field + problem.message" :issue="{ code: 'INVALID_PARAMS', message: problem.message, hint: problem.hint }" />
          <ErrorBox v-if="refused" :issue="refused" />
          <div class="row">
            <KeyButton keys="Ctrl+Enter" look="main" :unavailable="cannot" @press="run()">Run</KeyButton>
            <KeyButton v-if="form.dry_run" keys="Alt+I" :unavailable="cannot" @press="run(true)">Dry run</KeyButton>
            <span v-if="form.dry_run" class="muted small">A dry run says what it would do, and does nothing.</span>
          </div>
          <ConfirmBox v-if="asks" danger :title="`Run ${visible(operation)}?`" keep="Don’t run it" act="Run it" @keep="asks = null" @act="asks && begin(asks.params, asks.sentences)">
            <span v-for="sentence in asks.sentences" :key="sentence">{{ visible(sentence) }}</span>
          </ConfirmBox>
        </div>
        <CallResult v-if="call" :level="level" :operation="operation" :started="started" :lost="lost" />
        <section v-else class="card" aria-label="Result">
          <h2>Result</h2>
          <p class="muted">What the call answers shows here. A field left empty has its default, as in the command line; Shift+Enter gives a text another line.</p>
        </section>
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for its params…</p>
    <RouterLink v-else :to="pageIn(level, 'search')">Find another operation</RouterLink>
  </section>
</template>
