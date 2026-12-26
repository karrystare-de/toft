<script setup lang="ts">
// What is captured: a text, or a file with one. Only that is needed, and Ctrl+Enter keeps it. What it
// is to be is picked by a letter, or follows from what it says: a web address alone is a link.
//
// Nothing typed here is lost. It is a draft from the first letter on, the level's own, so it outlives
// Esc, a reload and the console; the box closes by itself only once the server has it as a capture;
// and one that is refused stays, with why.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { About } from '../../about'
import { type Act } from '../../acts'
import { failureOf, inLevel, type Issue, post, warningsIn } from '../../api'
import { useOneAtATime } from '../../changes'
import DraftLine from '../../components/DraftLine.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { savedUndo, type Typing, useDraft } from '../../drafts'
import { filesOf, useDrops } from '../../drops'
import { useKey, usePartKeys } from '../../keys'
import { notActive, pageIn } from '../../levels'
import { changed, tell, tellFailure } from '../../notices'
import { isNotRun } from '../../sending'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { startedAt } from '../../time'
import { takenBack, type Told } from '../../undos'
import { openIn } from '../artifacts/address'
import { sendFile } from '../library/sending'
import { useReading } from '../tasks/reading'
import ReadChips from '../tasks/ReadChips.vue'
import { type LineRead, many, type Read } from '../tasks/tasks'
import { boxOf, capturing, type Capturing, inboxOf, isAddress, type Kind, linesOf, placeOf, staysOpen, taken, takenAs } from './capturing'
import type { Captured } from './shapes'
import { captured, FOOT, HINTS, stayWords } from './words'

interface Line extends LineRead { left: Read[] }

const props = defineProps<{ to: Capturing }>()
const emit = defineEmits<{ close: []; log: [is: boolean] }>()
const router = useRouter()
const { level } = props.to
const place = placeOf(props.to)
const draft = useDraft(() => place)
const { keeper } = draft

const root = useTemplateRef('root')
const box = useTemplateRef('box')
const its = boxOf(props.to)
const file = computed(() => taken.get(its))

// -- what is typed: the draft, or while that is being saved, what comes after it
const texts = computed(() => draft.text?.texts)
/** Picked while nothing is typed yet, which is no draft. */
const before = ref<{ kind?: Kind; isAbout?: boolean }>({ kind: props.to.task === undefined ? undefined : 'task' })
const begins = ref(props.to.task ?? '') // what it says until something is typed, which is no draft either
const after = ref<string | null>(null)
const text = computed(() => after.value ?? (texts.value?.text as string | undefined) ?? begins.value)
const picked = computed(() => (texts.value ? texts.value.kind as Kind | undefined : before.value.kind))
const keep = computed<string[]>({
  get: () => (texts.value?.keep as string[] | undefined) ?? [],
  set: (words) => put({ keep: words }),
})
const kind = computed<Kind>(() => (file.value ? 'file' : picked.value ?? (isAddress(text.value) ? 'link' : 'note')))
watch(kind, (now) => emit('log', now === 'log'), { immediate: true })

// what it is about: what the page is that the box was opened over; or what the draft was begun over,
// which goes on from another page
const about = shallowRef<About | null>(props.to.about ?? null)
watch(() => texts.value?.about, (now) => {
  if (Array.isArray(now) && now[0]) about.value = { id: now[0], what: now[1] ?? 'artifact', name: now[2] ?? now[0] }
}, { immediate: true })
const isAbout = computed(() => !!about.value && (texts.value ? !!texts.value.about : before.value.isAbout ?? true))
const showsAbout = computed(() => !!about.value && kind.value !== 'log') // a line of the log has no links

/** What is typed is `more` from now on. A text that says nothing is no draft. */
function put(more: { text?: string; kind?: Kind; keep?: string[]; isAbout?: boolean }): void {
  if (after.value !== null) return // it is being saved as it is
  const typed = asTyped(more)
  before.value = { kind: typed.texts.kind as Kind | undefined, isAbout: !!typed.texts.about }
  begins.value = ''
  keeper?.typed(typed, !typed.texts.text)
}
function asTyped(more: Parameters<typeof put>[0] = {}): Typing {
  const now = { text: text.value, kind: picked.value, keep: keep.value, isAbout: isAbout.value, ...more }
  const all: Record<string, string | string[]> = { text: now.text }
  if (now.kind) all.kind = now.kind
  if (now.keep.length) all.keep = now.keep
  if (now.isAbout && about.value) all.about = [about.value.id, about.value.what, about.value.name]
  return { texts: all, was: {} }
}
/** The next one is as this box was opened, with nothing in it. */
function anew(): void {
  begins.value = ''
  about.value = props.to.about ?? null
  before.value = { kind: props.to.task === undefined ? undefined : 'task' }
}
const reading = useReading<Line>(() => text.value, keep, (line, kept) => (['log', 'file'].includes(kind.value) || !line
  ? null
  : post<Line>(inLevel(level, 'inbox', 'line'), { text: line.slice(0, READ), kind: kind.value, keep: kept })))
const { said, read } = reading
const READ = 4000 // characters: only the first line is read, which is cut long before
watch(kind, () => void reading.again())
watch(text, () => reading.changed()) // typed here, or come from elsewhere

const isFresh = ref(true) // nothing was typed since the box opened: what is in it is of the last time
const cameAs = ref<'lines' | 'picture' | 'file' | null>(null) // what was pasted or dropped just now
const why = shallowRef<Issue | null>(null) // why it is not kept
function type(event: Event): void {
  const now = (event.target as HTMLTextAreaElement).value
  isFresh.value = false
  why.value = null
  if (cameAs.value === 'lines' || !file.value) cameAs.value = (event as InputEvent).inputType === 'insertFromPaste' && linesOf(now) > 1 ? 'lines' : null
  if (after.value === null) put({ text: now })
  else after.value = now
}
const here = () => box.value?.focus()
function pick(as: Kind): void {
  if (as === 'file' && kind.value === 'file' && !file.value) return chooser.value?.click() // its key again
  put({ kind: as })
  why.value = null
  here()
}
function putBack(one: Read): void {
  here()
  reading.putBack(one)
}
/** A day and a priority that a note leaves in its title, as only a task has them. */
const stay = computed(() => (['note', 'idea'].includes(kind.value) ? stayWords(said.value?.left ?? []) : null))
const lines = computed(() => linesOf(text.value))
/** The line as the log will have it, but for the minute that it is kept in. */
const entry = computed(() => (kind.value === 'log' && text.value.trim() ? `${startedAt(new Date().toISOString()).slice(0, 5)} ${text.value.trim().split('\n')[0] ?? ''}` : null))
const title = computed(() => {
  const its = said.value
  if (!its?.title || !text.value.trim()) return null
  if (kind.value !== 'link' && lines.value < 2 && !its.read.length && !keep.value.length) return null
  return `${its.title}${lines.value > 1 && kind.value !== 'link' ? ` (and ${many(lines.value - 1, 'more line')})` : ''}`
})
const wasLeft = computed(() => isFresh.value && !!texts.value && !!text.value.trim())
async function empty(): Promise<void> {
  here()
  if (await draft.discard(here)) anew()
}

// -- a file
const isSending = ref<{ gone: number } | null>(null)
function take(files: File[], folders: string[] = []): void {
  if (saving.value) return
  const [one] = files
  why.value = null
  if (folders.length) why.value = { code: 'NOT_A_FILE', message: 'a folder can’t be captured', hint: 'Give a file in it, or link the folder in a note.' }
  else if (files.length > 1) why.value = { code: 'ONE_FILE', message: `${many(files.length, 'file')} are more than one capture takes`, hint: 'Give them one by one, or all at once to the Library, which takes many.' }
  else if (one && file.value) why.value = { code: 'ONE_FILE', message: `there is a file already: ${visible(file.value.name)}`, hint: 'Capture that one first, or take it out.' }
  else if (one) {
    const now = takenAs(one)
    taken.set(its, now)
    cameAs.value = now.isPicture ? 'picture' : 'file'
  }
  here()
}
function takeOut(): void {
  taken.delete(its)
  cameAs.value = null
  why.value = null
  here()
}
function rename(event: Event): void {
  if (file.value) taken.set(its, { ...file.value, name: (event.target as HTMLInputElement).value })
}
function pasted(event: ClipboardEvent): void {
  const data = event.clipboardData
  const { files, folders } = filesOf(data)
  // cells of a spreadsheet come as a picture of them too: they are a text
  if (!files.length && !folders.length || data?.types.includes('text/plain') && data.types.includes('text/html')) return
  event.preventDefault()
  take(files, folders)
}
const { over } = useDrops(() => root.value?.closest('dialog'), () => !saving.value, take)
const chooser = useTemplateRef('chooser')
function chosen(event: Event): void {
  const from = event.target as HTMLInputElement
  take([...from.files ?? []])
  from.value = '' // the same one can be chosen again
}
// what a paste put in, Ctrl+Z takes out, as it does with a text
const canTakeOut = () => !!file.value && !!cameAs.value && !saving.value
usePartKeys({
  name: 'In the text', at: () => box.value, later: '',
  lines: () => (canTakeOut() ? [['Take the file out', 'Ctrl+Z']] : []),
})
function undoPaste(event: KeyboardEvent): void {
  if (!event.ctrlKey || event.shiftKey || event.altKey || event.code !== 'KeyZ' || !canTakeOut()) return
  event.preventDefault()
  takeOut()
}

// -- keep it
const { alone } = useOneAtATime()
const saving = ref(false)
const fixed = computed(() => notActive(level))
let isGone = false
onBeforeUnmount(() => { isGone = true })
const missing = computed((): Issue | null => {
  if (kind.value === 'file') return file.value ? null : { code: 'VALUE_REQUIRED', message: 'there is no file yet', hint: 'Drop, paste or choose one. Or pick another kind.' }
  if (!text.value.trim()) return { code: 'VALUE_REQUIRED', message: 'there is nothing to capture yet', hint: 'Type a few words. Nothing else is needed.' }
  if (kind.value === 'link' && !isAddress(text.value.trim().split(/\s/)[0] ?? '')) {
    return { code: 'INVALID_PARAMS', message: 'a link begins with http:// or https://', hint: 'Paste the whole address first, or make it a note with Alt+N.' }
  }
  return null
})
function press(): void {
  if (saving.value) return
  why.value = missing.value
  if (why.value) here()
  else void save()
}
const save = (confirm = false) => alone(async () => {
  why.value = null
  const { value: one } = file
  const words = text.value.trim()
  const [as, stays, sent] = [kind.value, staysOpen.value, draft.text ?? (begins.value ? asTyped() : null)]
  const saves = draft.text ? draft.saves() : null
  const more = { text: words, draft: saves?.draft, about: showsAbout.value && isAbout.value ? about.value?.id : undefined }
  saving.value = true
  if (stays) {
    after.value = '' // the next one can be typed at once
    here()
  }
  try {
    const answer = one ? await send(one, { ...more, confirm }) : await post<Captured>(inLevel(level, 'inbox', 'capture'), {
      ...more, kind: as, keep: keep.value.length ? keep.value : undefined, read_on: as === 'task' ? said.value?.read_on : undefined,
    })
    if (one) taken.delete(its)
    cameAs.value = null
    if (one && !answer.added) return isThere(answer, words, saves)
    void saves?.over(true)
    anew()
    goOn('')
    done(answer, sent, words)
    if (!stays && !isGone) emit('close')
  } catch (error) {
    const failure = failureOf(error)
    void saves?.over(isNotRun(failure) ? null : false).then((isWell) => { // the answer alone was lost
      if (isWell && !isGone && why.value === failure) why.value = null
    })
    goOn(sent?.texts.text as string | undefined ?? '')
    if (isGone) tellFailure({ ...failure, message: `Not captured to ${inboxOf(level)}: ${failure.message}` }, { label: 'Open it again', run: () => { capturing.value = props.to } })
    else why.value = failure
  } finally {
    saving.value = false
    if (!isGone) void nextTick(here)
  }
})
/** The Library has the file already, and nothing took what was typed with it: that stays. */
function isThere({ id, name, warnings = [] }: Captured & { warnings?: Issue[] }, words: string, saves: ReturnType<typeof draft.saves>): void {
  void saves?.over(false)
  goOn(words)
  tell(`Nothing was captured: ${visible(name)} is in the Library already.${words ? ' What you typed is still in the box.' : ''}`, {
    warnings, act: { label: 'Open it', run: () => { capturing.value = null; void router.push(openIn(level, { id, type: 'library_file' })) } },
  })
  if (!words && !isGone) emit('close')
}
/** The next one goes on from `rest`, with what was typed while the last one was saved. */
function goOn(rest: string): void {
  const { value: next } = after
  after.value = null
  if (next?.trim()) put({ text: [rest, next].filter(Boolean).join('\n') })
  isFresh.value = false
}
async function send({ file: of, name }: { file: File; name: string }, more: { text: string; draft?: object; about?: string; confirm: boolean }): Promise<Captured & Told> {
  isSending.value = { gone: 0 }
  try {
    return await sendFile<Captured>(level, of, {
      name: name.trim() || of.name, text: more.text || undefined, draft: more.draft, about: more.about, confirm: more.confirm || undefined,
    }, (gone) => { isSending.value = { gone } }, ['inbox', 'file']).answer
  } finally {
    isSending.value = null
  }
}
/** Say what became of it, with an Undo that has the text in the box again. */
function done(answer: Captured & Told, sent: Typing | null, words: string): void {
  const isLog = answer.kind === 'log'
  const to = isLog ? pageIn(level, 'daily', answer.day ?? '') : pageIn(level, 'inbox')
  changed(captured(answer, level, words), sent && keeper ? savedUndo(keeper, sent, answer, () => undefined) : takenBack(answer), {
    act: { label: isLog ? 'Open the log' : 'Open the Inbox', run: () => { capturing.value = null; void router.push(to) } },
    warnings: warningsIn(answer),
  })
}
useKey(() => (showsAbout.value ? 'about' : undefined), () => put({ isAbout: !isAbout.value }), { does: () => `${isAbout.value ? 'Don’t link' : 'Link'} it to ${aboutWhat.value}` })
useKey(() => 'keepOpen', () => { staysOpen.value = !staysOpen.value }, { does: () => (staysOpen.value ? 'Close it after this one' : 'Keep it open for the next one') })
const KIND_BUTTONS: [kind: Kind, act: Act, label: string][] = [
  ['note', 'asNote', 'Note'], ['task', 'asTask', 'Task'], ['idea', 'asIdea', 'Idea'], ['link', 'asLink', 'Link'], ['file', 'asFile', 'File'], ['log', 'asLog', 'Today’s log'],
]
const notNow = (as: Kind) => (saving.value ? 'It is being kept' : file.value && as !== 'file' ? 'There is a file: take it out first' : null)
onMounted(() => {
  root.value?.closest('dialog')?.addEventListener('paste', pasted) // wherever in it the focus is
  void reading.again()
})
/** `this run`; of a draft that was begun over another page, `the run`. */
const aboutWhat = computed(() => about.value && `${about.value.id === props.to.about?.id ? 'this' : 'the'} ${about.value.what}`)
/** The dialog is open now: the cursor goes to the end of what is there. */
function begin(): void {
  here()
  const end = text.value.length
  box.value?.setSelectionRange(end, end)
}
defineExpose({ begin })
</script>

<template>
  <div ref="root" class="stack capture-form">
    <div class="row tight capture-kinds" role="group" aria-label="What it is">
      <span class="muted small" aria-hidden="true">Alt +</span>
      <KeyButton v-for="[as, act, says] in KIND_BUTTONS" :key="as" :act="act" look="chip" :on="kind === as" :unavailable="notNow(as)" @press="pick(as)">{{ says }}</KeyButton>
    </div>
    <template v-if="kind === 'file'">
      <div v-if="!file" class="row capture-drop" :class="{ over }">
        <ShapeIcon shape="file" /><span>Drop a file here, or paste one.</span>
        <KeyButton alike small @press="chooser?.click()">Choose one</KeyButton><KeyHint act="asFile" />
      </div>
      <div v-else class="row capture-file">
        <span class="capture-sign" :class="{ 'is-picture': file.isPicture }" aria-hidden="true">{{ file.isPicture ? 'picture' : visible((file.name.split('.').pop() ?? '').slice(0, 4).toUpperCase()) }}</span>
        <div class="stack grow">
          <input type="text" class="line" :value="file.name" aria-label="Its name" maxlength="200" autocomplete="one-time-code" form="nowhere" @input="rename">
          <span class="muted small">{{ humanSize(file.file.size) }}. It is on this page only until it is captured.</span>
        </div>
        <KeyButton alike small :unavailable="saving ? 'It is being kept' : null" @press="takeOut">Take it out</KeyButton>
      </div>
      <input ref="chooser" type="file" hidden aria-label="Choose a file" autocomplete="one-time-code" form="nowhere" @change="chosen">
    </template>
    <textarea
      ref="box" class="capture-text" :value="text" :readonly="saving && after === null" aria-label="What to capture" :placeholder="HINTS[kind]" rows="4"
      autocomplete="one-time-code" form="nowhere" spellcheck="false" @input="type" @keydown="undoPaste"
    />
    <DraftLine :draft="draft" open @gone="here" />
    <div v-if="wasLeft" class="row tight">
      <span class="muted small">Still here{{ draft.keeper?.state.keptAt ? ` from ${startedAt(draft.keeper.state.keptAt)}` : '' }}: it was not captured.</span>
      <KeyButton alike small @press="empty">Empty it</KeyButton>
    </div>
    <div v-if="kind === 'link' && !picked" class="row tight capture-took" role="status">
      <span class="grow">A web address alone, so it is a link.</span>
      <KeyButton alike small @press="pick('note')">Keep it as a note</KeyButton><KeyHint act="asNote" />
    </div>
    <div v-else-if="cameAs" class="row tight capture-took" role="status">
      <span v-if="cameAs === 'lines'" class="grow">{{ lines }} lines, so it stays one {{ kind === 'log' ? 'entry' : kind }}: the first line is its {{ kind === 'log' ? 'beginning' : 'title' }}.</span>
      <template v-else>
        <span class="grow">{{ cameAs === 'picture' ? 'A picture, so it is a file now, named by its time.' : 'A file, so it is one here too, with its own name.' }}</span>
        <KeyButton alike small @press="takeOut">Take it out</KeyButton><KeyHint act="undo" />
      </template>
    </div>
    <div v-if="read.length && kind !== 'file'" class="row tight read-off">
      <span class="muted small">Read at the line’s end:</span>
      <ReadChips :read="read" :today="said?.read_on ?? ''" @back="putBack" />
    </div>
    <div v-if="stay" class="row tight">
      <span class="small">{{ stay }}</span>
      <KeyButton alike small @press="pick('task')">Make it a task</KeyButton><KeyHint act="asTask" />
    </div>
    <p v-if="title" class="small capture-title"><span class="muted">Title:</span> {{ visible(title) }}</p>
    <p v-else-if="entry" class="small capture-title"><span class="muted">The line:</span> {{ visible(entry) }}</p>
    <p v-if="fixed" class="small waits" role="alert">{{ fixed }}. What you type here can’t be kept in it.</p>
    <ErrorBox v-if="why" :issue="why">
      <KeyButton v-if="why.code === 'COPY_NOT_CONFIRMED'" alike small @press="save(true)">Keep it all the same</KeyButton>
    </ErrorBox>
    <div v-if="showsAbout && about" class="row">
      <label class="check capture-about"><input type="checkbox" :checked="isAbout" :disabled="after !== null" @change="put({ isAbout: !isAbout })"><span>About: {{ aboutWhat }} <b>{{ visible(about.name) }}</b></span> <KeyHint act="about" /></label>
    </div>
    <div class="row">
      <label class="check grow"><input v-model="staysOpen" type="checkbox">Keep it open for the next one <KeyHint act="keepOpen" /></label>
      <KeyButton act="cancel" @press="emit('close')">Close</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="fixed ?? (saving ? 'It is being kept' : null)" @press="press">Capture</KeyButton>
    </div>
    <p v-if="isSending && file" class="muted small" role="status">Sending {{ visible(file.name) }}: {{ humanSize(isSending.gone) }} of {{ humanSize(file.file.size) }}.</p>
    <p class="muted small">{{ FOOT[kind] }} <KeptLine v-if="draft.keeper && draft.text" :state="draft.keeper.state" esc /><template v-else>What you typed stays here when you close it.</template></p>
  </div>
</template>
