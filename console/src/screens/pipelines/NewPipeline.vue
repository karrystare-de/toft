<script setup lang="ts">
// New pipeline: its name, what it reads and the table it writes, which toft makes a notebook of. It
// saves no pipeline and starts nothing. What is typed is the draft of the level's new pipeline
// (`drafts.ts`), so Esc loses nothing; what is wrong with it is told as it is typed, at its field.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Failure, failureOf, type Issue } from '../../api'
import DraftLine from '../../components/DraftLine.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import { copyText } from '../../copy'
import { type Draft, savedUndo } from '../../drafts'
import { type Sent, useDrafted } from '../../forms'
import { labelOf, pageIn } from '../../levels'
import { awayFrom, changed, nextAct, tell } from '../../notices'
import { isNotRun } from '../../sending'
import { humanSize } from '../../size'
import { many, visible } from '../../text'
import { takenBack, type Undo } from '../../undos'
import { show } from '../notebooks/frames'
import AnswerField from './AnswerField.vue'
import type { Started } from '../search/form'
import { failureIn } from '../search/started'
import { ANSWERS, FROM, type Given, type Made, makeIt, openNext, type Param, type Problem, type Source, useLook } from './newone'

const props = defineProps<{ level: string; draft: Draft }>()
const emit = defineEmits<{ cancel: []; made: [made: Made] }>()
const router = useRouter()
const levelName = computed(() => visible(labelOf(props.level)))

// -- what is typed -------------------------------------------------------------------------------
const texts = computed(() => (props.draft.text?.texts ?? {}) as Given)
const typed = (param: Param) => texts.value[param] ?? ''
const sourceOf = (given: Given): Source | null => (Object.keys(FROM) as Source[]).find((one) => FROM[one].some((param) => given[param])) ?? null
const source = ref<Source>(sourceOf(texts.value) ?? 'query')
// one that is kept comes a moment after the form, or in place of this one
watch(texts, (now) => { source.value = sourceOf(now) ?? source.value })
function write(given: Given): void {
  props.draft.keeper?.typed({ texts: given as Record<string, string>, was: {} }, !Object.values(given).some((text) => text.trim()))
}
/** What was typed for the other source, for who goes back to it. */
const other = shallowRef<Given>({})
function readFrom(now: Source): void {
  if (now !== source.value) {
    const { name, table, ...its } = texts.value
    source.value = now
    write({ ...(name === undefined ? {} : { name }), ...other.value, ...(table === undefined ? {} : { table }) })
    other.value = its
  }
  void nextTick(() => fieldOf(FROM[now][0])?.focus())
}
/** The table's field was emptied: it stays so until the name changes. */
const isEmptied = ref(false)
function set(param: Param, text: string): void {
  refused.value = send.refused = null
  if (param === 'name') isEmptied.value = false
  if (param === 'table') isEmptied.value = !text.trim()
  // none is one that follows, so an empty one is not kept
  write(Object.fromEntries(Object.entries({ ...texts.value, [param]: text }).filter(([one, its]) => its.trim() || one !== 'table')))
}

// -- what is known of it -------------------------------------------------------------------------
const isSent = ref(false)
const given = (): Given => Object.fromEntries(ANSWERS.flatMap((param) => (typed(param).trim() ? [[param, typed(param).trim()]] : [])))
const { look, unread, isOf, said } = useLook(() => props.level, given, () => source.value, () => isSent.value)
const table = computed(() => typed('table') || (isEmptied.value ? '' : said.value?.follows ?? ''))
/** What is sent, which is what the command shows: no answer has blanks around it. */
const asks = (): Given => ({ ...given(), table: table.value.trim() })
const NO_TABLE = computed<Problem>(() => ({
  param: 'table', code: 'VALUE_REQUIRED', message: 'it needs a table to write to', hint: 'A lake and a table, such as sales.orders_month.',
  use: said.value?.follows ? [said.value.follows] : [],
}))
const problems = computed(() => {
  const found = (said.value?.problems ?? []).filter(({ param }) => isOf(param) && (param !== 'table' || !isEmptied.value))
  return isEmptied.value && isSent.value ? [...found, NO_TABLE.value] : found
})
const wrongIn = (param: Param) => problems.value.find((problem) => problem.param === param)
/** Whether `param` has an answer that would do. */
const isRight = (param: Param) => !!typed(param).trim() && isOf(param) && !wrongIn(param)
const tableSays = computed(() => {
  const now = said.value
  if (!now || !table.value || !isOf('table') || !isOf('name') || now.there === null) return null
  if (!now.there) return { is: 'new', text: 'New: its first run makes it, with the columns of the rows.' }
  const by = now.written_by.length ? `, written by ${now.written_by.join(', ')}` : ''
  return { is: 'there', text: `${table.value.trim()} is there already${now.rows === null ? '' : `: ${many(now.rows, 'row')}`}${by}. The notebook adds rows to it: change mode in its cell if you want another way.` }
})

/** The names there are, by the param that takes them: null until they are known. */
const names = ref<Partial<Record<Param, string[]>>>({})
const hasNone = computed(() => source.value === 'query' && !given().query && !given().profile && names.value.query?.length === 0 && names.value.profile?.length === 0)
const files = computed(() => (typed('file').trim() ? [] : (names.value.file ?? []).filter((one) => !one.endsWith('/')).slice(0, 4)))

// -- making it -----------------------------------------------------------------------------------
const box = useTemplateRef('box')
const fieldOf = (param: Param) => box.value?.querySelector<HTMLInputElement>(`input[data-param=${param}]`)
/** The next one begins empty while this is made. */
const send = useDrafted<Given>({
  level: props.level, form: 'a new pipeline', first: () => fieldOf('name'), close: () => undefined,
  text: () => props.draft.text?.texts ?? null, type(now) {
    isSent.value = isEmptied.value = false
    write(now ?? {})
  },
})
const making = computed(() => (send.going ? 'It is being made' : null))
const refused = shallowRef<Issue | null>(null)
/** The answers that were sent and nobody said what came of, and the key that they were sent with: the
 * same ones find it by that. */
let unsure: { of: string; once: string } | null = null
const isUnsure = () => unsure?.of === JSON.stringify([props.level, asks()])

async function toWrong(): Promise<void> {
  await nextTick()
  box.value?.querySelector<HTMLInputElement>('input[aria-invalid=true]')?.focus()
}
async function make(): Promise<void> {
  if (send.going) return
  refused.value = null
  isSent.value = true
  const its = asks()
  let isWrong = false
  let made: Made | undefined
  const isWaited = await send.send(async (one) => {
    const now = one.isHere() ? await makes(its, one) : await makesLater(its, one)
    if (now instanceof Failure || !now) return now || new Failure({ code: 'NOT_SENT', message: 'it was not sent', hint: 'Make it again.' })
    if ('notebook' in now) made = now
    else if (one.isHere()) isWrong = true
    else return new Failure({ ...now, hint: now.hint ?? '', level: props.level })
    return !isWrong
  }, { what: 'The notebook', done: 'made', not: 'No notebook was made' })
  if (isWrong) await toWrong()
  if (isWaited && made) emit('made', made)
}
const saidOf = (notebook: string) => `Made notebooks/${notebook}. No pipeline is saved, and nothing ran.`
type Came = Made | Problem | Failure | null
/** Make what the form says. A problem is one of its fields'. */
async function makes(its: Given, one: Sent): Promise<Came> {
  const { level, draft } = props
  if (!isUnsure()) { // else the name may be taken by the one that these made
    const now = await look().catch(failureOf)
    if (now instanceof Failure) return now
    const [first] = isEmptied.value && one.isHere() ? [NO_TABLE.value] : now.problems
    if (first) return first
    unsure = { of: JSON.stringify([level, its]), once: crypto.randomUUID() }
  }
  const [keeper, sent, saves, once] = one.isHere() ? [draft.keeper, draft.text, draft.saves(), unsure?.once] : []
  if (!keeper || !sent || !saves || !once) return one.isHere() ? null : makesLater(its, one)
  try {
    const said = await makeIt(level, { ...its, once, draft: saves.draft }, (why) => { if (one.isHere()) refused.value = why })
    unsure = null
    const failure = failureIn(said)
    if (failure) throw failure
    void saves.over(true)
    return shows(said, savedUndo(keeper, sent, said, () => undefined), one)
  } catch (error) {
    return notMade(failureOf(error), saves, its, one)
  }
}
/** One that waited for the one before, while its reader typed the one after it: that is the draft. */
async function makesLater(its: Given, one: Sent): Promise<Came> {
  try {
    const said = await makeIt(props.level, { ...its, once: crypto.randomUUID() }, () => undefined)
    return failureIn(said) ?? shows(said, takenBack(props.level, said), one)
  } catch (error) {
    return failureOf(error)
  }
}
const wayTo = (level: string, one: Sent) => (one.goes() ? undefined : nextAct('Open it', () => router.push(pageIn(level, 'notebooks'))))
function shows(said: Started, undo: Undo, one: Sent): Made {
  const { level } = props
  const made = said.report as unknown as Made
  show(level, made.notebook)
  changed(saidOf(made.notebook), { ...undo, back: async (step) => {
    const more = await undo.back(step)
    if (router.currentRoute.value.path === pageIn(level, 'notebooks')) {
      openNext(level)
      await router.push(pageIn(level, 'pipelines'))
    }
    return more
  } }, { warnings: said.warnings, act: wayTo(level, one) })
  return made
}
/** It was refused; or its answer alone was lost, and the draft says that it was made. */
async function notMade(why: Failure, saves: NonNullable<ReturnType<Draft['saves']>>, its: Given, one: Sent): Promise<Came> {
  const isForgotten = why.code === 'STARTED_NOT_FOUND' // the console was started again: its key says nothing now
  if (isForgotten || !isNotRun(why)) unsure = null
  if (await saves.over(isForgotten || isNotRun(why) ? null : false)) {
    const name = String(saves.draft.texts.name).trim()
    const notebook = `${name}.ipynb`
    show(props.level, notebook)
    tell(saidOf(notebook), { act: wayTo(props.level, one), on: awayFrom(props.level, 'the notebook of a new pipeline was made.') })
    return { name, notebook, table: its.table ?? '' } as Made
  }
  const now = one.isHere() ? await look().catch(() => null) : null // what is wrong now is said at its field
  return now?.problems[0] ?? why
}
async function discard(): Promise<void> {
  if (await props.draft.discard()) emit('cancel')
}
async function copy(): Promise<void> {
  try {
    const { command } = await look()
    if (command) await copyText(command, 'the command', `Here it is, to select: ${command}`, props.level)
  } catch (error) {
    refused.value = failureOf(error)
  }
}
</script>

<template>
  <FormBox title="New pipeline" @cancel="emit('cancel')">
    <p class="muted">toft makes a notebook with these steps in it. It saves no pipeline and runs nothing: you do that in the notebook.</p>
    <DraftLine :draft="draft" opens="" open alone @gone="fieldOf('name')?.focus()" />
    <KeptHere :form="send" />
    <div ref="box" class="new-pipeline">
      <AnswerField :model-value="typed('name')" :level="level" param="name" such="for example orders_month" :problem="wrongIn('name')" @update:model-value="set('name', $event)">
        <template #name><span class="muted small">required</span></template>
        <span v-if="isRight('name')" class="small">Free. Its notebook will be <span class="mono">notebooks/{{ visible(typed('name').trim()) }}.ipynb</span>.</span>
        <span v-else class="muted small">The pipeline and its notebook are both called so.</span>
      </AnswerField>
      <div class="param">
        <div class="param-name"><b>source</b><span class="muted small">what it reads</span></div>
        <div class="param-value">
          <div class="row tight" role="group" aria-label="What it reads">
            <KeyButton act="fromQuery" look="chip" :on="source === 'query'" @press="readFrom('query')">A saved query</KeyButton>
            <KeyButton act="fromFile" look="chip" :on="source === 'file'" @press="readFrom('file')">A file</KeyButton>
          </div>
          <template v-if="source === 'query'">
            <p v-if="hasNone" class="small">{{ levelName }} has no saved query and no profile yet. Save one on the Queries screen, or take a file.</p>
            <div class="new-pipeline-two">
              <AnswerField within offers :model-value="typed('query')" :level="level" param="query" such="Pick a saved query" :problem="wrongIn('query')" @names="names.query = $event" @update:model-value="set('query', $event)">
                <span v-if="isRight('query') && said?.about" class="muted small">{{ visible(said.about) }}</span>
              </AnswerField>
              <AnswerField within offers :model-value="typed('profile')" :level="level" param="profile" such="Pick a profile" :problem="wrongIn('profile')" @names="names.profile = $event" @update:model-value="set('profile', $event)">
                <span v-if="isRight('profile') && said?.platform" class="muted small">{{ visible([said.platform, said.environment].filter(Boolean).join(', ')) }}</span>
              </AnswerField>
            </div>
            <p v-if="isRight('query') && said?.binds.length" class="small">It asks for <span class="mono">{{ visible(said.binds.join(', ')) }}</span>: give the values in the notebook’s source cell.</p>
            <div v-if="said?.production && isOf('profile')" class="new-pipeline-note" role="status"><span class="pill is-partial">prod</span><span>The notebook opens a prod session for it. Its dry run reads prod too.</span></div>
          </template>
          <template v-else>
            <div class="new-pipeline-two">
              <AnswerField within offers :model-value="typed('scope')" :level="level" param="scope" such="Pick a scope" :problem="wrongIn('scope')" @names="names.scope = $event" @update:model-value="set('scope', $event)" />
              <AnswerField within offers :model-value="typed('file')" :level="level" param="file" :scope="typed('scope').trim()" such="for example 2026/rates.csv" :problem="wrongIn('file')" @names="names.file = $event" @update:model-value="set('file', $event)">
                <span v-if="isRight('file') && said?.bytes !== null && said" class="small">It is there: {{ humanSize(said.bytes) }}.</span>
                <div v-else-if="files.length" class="row tight new-pipeline-files"><KeyButton v-for="one in files" :key="one" alike small @press="set('file', one)"><span class="mono">{{ visible(one) }}</span></KeyButton></div>
              </AnswerField>
            </div>
          </template>
        </div>
      </div>
      <AnswerField offers :model-value="table" :level="level" param="table" such="for example sales.orders_month" :problem="wrongIn('table')" @update:model-value="set('table', $event)">
        <template #name><span class="muted small">where it writes</span></template>
        <span v-if="tableSays?.is === 'new'" class="small">{{ tableSays.text }}</span>
        <div v-else-if="tableSays" class="new-pipeline-note">{{ visible(tableSays.text) }}</div>
        <span v-if="!typed('table')" class="muted small">A lake and a table. It follows the name until you change it.</span>
      </AnswerField>
    </div>
    <ErrorBox v-if="unread" :issue="unread">What there is can’t be asked for now. It is asked again as you type.</ErrorBox>
    <ErrorBox v-if="send.refused ?? refused" :issue="(send.refused ?? refused)!" />
    <div v-if="said" class="command">
      <code class="grow">{{ said.command ? visible(said.command) : 'No command has these words: make it here.' }}</code>
      <KeyButton act="copyCall" small :unavailable="said.command ? null : 'No command has these words'" @press="copy">Copy as command</KeyButton>
    </div>
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="making" @press="make">Make the notebook</KeyButton>
    </div>
    <div class="row">
      <span class="muted small grow"><KeptLine v-if="draft.keeper && draft.text" :state="draft.keeper.state" esc /><template v-else>Esc keeps what you typed, and closes this.</template></span>
      <KeyButton v-if="draft.text" act="discard" small @press="discard">Discard</KeyButton>
    </div>
  </FormBox>
</template>
