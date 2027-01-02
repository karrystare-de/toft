<script setup lang="ts">
// The editor of a document, on its page. It is asked for when a document is opened, so the other
// pages don't wait for it. What it does with the text is the keeper's (`keeper.ts`).
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { type Failure, failureOf } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import LitBar from '../../components/LitBar.vue'
import { copyText } from '../../copy'
import type { Editor, Place } from '../../editor/editor'
import type { Known } from '../../editor/embeds'
import type { Put, Spot } from '../../editor/files'
import type { Outlined } from '../../editor/heads'
import type { Lit } from '../../editor/lit'
import { openWhenLoaded } from '../../editor/load'
import type { Spot as Cursor } from '../../editor/starts'
import { NO_TODO, type Todo } from '../../editor/ticks'
import { useKey, usePartKeys } from '../../keys'
import { INTO_TEXT, isTextAwaited, lastKey, meant, noText, sinceLetter, toText } from '../../letters'
import { lazily } from '../../lazy'
import { stepOf } from '../../looking'
import { MOMENT } from '../../moment'
import { attempt, tell } from '../../notices'
import { going } from '../../shell/going'
import { type Sought, soughtIn } from '../../sought'
import { forgetFound } from '../../tabs'
import { visible } from '../../text'
import { useTextFind } from '../../textfind'
import { useKept } from '../../visits'
import { type Bringing, leftFrom } from './bringing'
import type { Editing, Keeper } from './keeper'
import { lookingFor } from './looking'
import { namingFor } from './naming'
import { placeKept, usePlace } from './places'
import { nothingSeen, usePrinting } from './printing'
import type { Document } from './shapes'

const props = defineProps<{
  keeper: Keeper
  title: string
  readOnly: boolean
  /** Why it is read-only, in words. */
  fixed?: string | null
  /** Whether it was just made: the cursor goes into it from wherever it is. */
  first: boolean
  heading?: string | null
  /** What it is, for the paper that it is printed on. */
  document?: Document | null
  /** Where its cursor was last, as the server says it; and whether it is today's log. */
  kept?: Cursor | null
  log?: boolean
  /** Ctrl+Z in the text, before the text has it: `Opening.back`. */
  back?: () => boolean
}>()
const emit = defineEmits<{ follow: [target: string | null]; task: [todo: Todo]; /** The headings, and which of them its reader is under. */ outlined: [now: Outlined] }>()
const box = useTemplateRef('box')
const failure = shallowRef<Failure | null>(null)
const leftOut = ref<string | null>(null)
const open = ref(false)
const place = shallowRef<Place | null>(null)
useKept('place', place)
let editor: Editor | null = null
const moved = usePlace(() => props.keeper, () => (props.readOnly ? null : editor?.spot() ?? null))
// the library's part of a text, which the pages without one don't wait for
const InText = lazily(async () => (await import('./InText.vue')).default, 'the files in the text')
const sight = shallowRef<string[]>([])
/** The files that part has not taken yet: what comes before it is loaded waits for it. */
const given = shallowRef<readonly Bringing[]>([])
const waiting = computed(() => given.value.flatMap(({ files }) => files.map(({ name }) => name)))

/** The place that the `/` menu asked files for, and the browser's own question for them. */
let askedFor: Spot | null = null
const picker = useTemplateRef<HTMLInputElement>('picker')
function picked(): void {
  const files = [...picker.value?.files ?? []]
  if (picker.value) picker.value.value = '' // the same file can be given again
  if (askedFor && files.length) given.value = [...given.value, { files, folders: [], spot: askedFor, how: 'dropped' }]
  askedFor = null
  editor?.focus()
}
async function copies(code: string | null): Promise<void> {
  if (code === null) return tell('The cursor is in no block of code: nothing was copied.')
  if (await attempt(() => copyText(code, 'the code'))) tell('Copied the code.')
}

function tasks(todo: Todo | null): void {
  if (todo) emit('task', todo)
  else tell(NO_TODO)
}
/** Whether a look at a link shows, which has the Esc of the text; with the focus elsewhere it is the page's. */
const peeks = ref(false)
useKey(() => (peeks.value ? 'cancel' : undefined), () => editor?.unpeek(), { does: () => 'Close the preview', spare: true, aside: true })
function noLook(link: string | null): void {
  if (link === null) tell('The cursor is in no [[link]].', { hint: 'Put it in one, and press Ctrl+Shift+Enter again.' })
  else tell('A saved preset has no preview: the text shows what it brings.')
}

// what a search found it by: its places are lit until Esc, and who comes back finds them so
const router = useRouter()
const lit = shallowRef<Lit | null>(null)
/** The words, and whether the line that was found is there; null once they are put out. */
const by = shallowRef<{ text: string; isThere: boolean } | null>()
useKept('found', by)
let asked = by.value === undefined ? soughtIn(stepOf(router), props.keeper.id) : null
function goToFound({ text, snippet }: Sought): void {
  if (!editor) return
  by.value = { text, isThere: editor.light(text, snippet) }
  staysInSight()
}
function putOut(): void {
  by.value = null
  forgetFound(router)
}
/** What still comes over the text (the bar, a design's sections) pushes it down: for a moment the page
 * goes along, until its reader goes on, takes hold of the page or looks at something else. */
let stays: () => void = () => undefined
function staysInSight(): void {
  const [page, at] = [box.value?.closest('.page'), editor?.place().cursor]
  stays()
  if (!page) return
  const began = performance.now()
  const its = new ResizeObserver(() => {
    if (editor?.place().cursor === at && lastKey() < began) editor?.inSight()
    else stays()
  })
  const holds = new AbortController()
  const end = window.setTimeout(() => { stays() }, 2000)
  stays = () => {
    its.disconnect()
    holds.abort()
    window.clearTimeout(end)
  }
  its.observe(page)
  const { signal } = holds
  for (const hold of ['wheel', 'pointerdown']) window.addEventListener(hold, () => { stays() }, { passive: true, signal })
  window.document.addEventListener('visibilitychange', () => { stays() }, { signal })
}
onBeforeUnmount(() => { stays() })
onBeforeUnmount(router.afterEach(async (to, from, failed) => {
  if (failed || to.path !== from.path) return
  await nextTick() // the step it is at now has its own (`useKept`)
  const again = soughtIn(stepOf(router), props.keeper.id) // Ctrl+K found it anew
  if (!again) return
  if (!editor) return void (asked = again) // its text is still on its way
  goToFound(again)
  editor.arrive()
}))

const { find, findIfAsked } = useTextFind(() => box.value, () => editor)
useKey(() => 'find', find, { does: () => 'Find in the text', enabled: () => !failure.value }) // the browser's, when the text never comes
let mine: Editing | undefined
/** Whether the reader asked for the text: with its key, or with what made it or opened it at a place. */
let isAsked = false
onMounted(async () => {
  isAsked = props.first || !!props.heading || isTextAwaited('intoText')
  // else it takes the cursor by itself, at what was found in one that is read-only too, unless another field was
  // asked for, as with F2, or its reader went on meanwhile
  const comes = isAsked || ((!props.readOnly || !!asked) && isAtStart() && ![...INTO_TEXT, 'find' as const].some(isTextAwaited))
  if (!comes && !isTextAwaited('find')) noText()
  try {
    editor = await openWhenLoaded(() => box.value && {
      box: box.value, text: props.keeper.text(), name: `Text of ${props.title}`, readOnly: props.readOnly, spells: true,
      place: place.value ?? undefined, start: { kept: props.keeper.spot() ?? placeKept(props.keeper.level, props.keeper.id, props.kept), log: props.log }, moved, typed(made) { props.keeper.typed(mine, made); leftOut.value = editor?.leftOut() ?? null },
      untaken(is) { props.keeper.missed(is, mine) }, follow: (target) => emit('follow', target), naming: namingFor(props.keeper.level, props.keeper.id),
      peeks: { look: lookingFor(props.keeper.level, props.keeper.id), none: noLook, shows: (is) => { peeks.value = is } },
      lit(now) { lit.value = now; if (!now) putOut() }, pageFinds: true,
      sees: (links) => { sight.value = links }, outlined: (now) => { emit('outlined', now) },
      takes: (brought, spot, how) => { given.value = [...given.value, { ...brought, spot, how }] },
      asks(spot) { askedFor = spot; picker.value?.click() },
      copies, tasks, back: () => props.back?.() ?? false,
    })
  } catch (error) {
    failure.value = failureOf(error)
  }
  if (!editor) return isTextAwaited('intoText') || isTextAwaited('find') ? meant() : noText() // it never comes
  const { text, show, echo, spot, leftOut: isLeftOut } = editor
  mine = { text, spot, show(other) { show(other); leftOut.value = isLeftOut() }, echo(made) { echo(made); leftOut.value = isLeftOut() } }
  props.keeper.attach(mine)
  leftOut.value = editor.leftOut()
  open.value = true
  await nextTick() // what is not shown yet takes no focus
  const isHere = comes && (isAsked || await isComing())
  if (!box.value) return // it was left meanwhile
  if (props.heading) goTo(props.heading)
  else if (asked) goToFound(asked)
  else if (by.value) editor?.light(by.value.text, null)
  if (findIfAsked()) return
  if (isHere) editor?.arrive()
  else noText()
})
/** Whether the reader went to this page and is still at its start: a link that the page was left by, a
 * box that opened meanwhile and the page beside keep the focus, and who pressed G goes elsewhere. */
function isAtStart(): boolean {
  const at = document.activeElement
  if (!box.value || going.value !== null) return false // it was left meanwhile, or is
  return at && at !== document.body ? at.contains(box.value) : !box.value.closest('.beside-page')
}
/** Letters that were typed before the text was there went nowhere, and the rest of them doesn't go
 * into it alone: it waits until nobody types. */
async function isComing(): Promise<boolean> {
  for (let left = MOMENT - sinceLetter(); left > 0; left = MOMENT - sinceLetter()) await new Promise((over) => setTimeout(over, left))
  return isAtStart() && document.activeElement !== box.value // who is in it already writes there
}
onBeforeUnmount(() => {
  if (mine) props.keeper.leave(mine)
  const [name, ...more] = waiting.value
  if (name) tell(`The page was left before ${more.length ? `${more.length + 1} files` : `“${visible(name)}”`} could be added.`, { on: leftFrom(props.keeper.level) })
  if (editor) place.value = editor.place()
  editor?.close()
})
watch(() => props.readOnly, (on) => editor?.fix(on))
function focus(): void {
  if (editor) return editor.focus()
  if (failure.value) return
  isAsked = true
  toText()
}
/** Show a section of the text, and go on from there. */
function goTo(heading: string): void {
  if (editor?.goTo(heading)) return
  meant() // no cursor comes
  tell('The document has no section of that name any more.', { hint: 'Its text says what it is called now, or that it is gone.' })
}
useKey(() => 'intoText', focus, { does: () => (box.value === document.activeElement ? '' : 'Into the text'), enabled: () => !failure.value })
const seen = nothingSeen()
const { print } = usePrinting({
  keeper: () => props.keeper, title: () => props.title, document: () => props.document, seen,
  read: (by) => editor?.reading(by) ?? null,
  isMeant() { // that of the page beside while the focus is there, else the page's own
    const there = document.activeElement?.closest('.beside-page')?.querySelector('.editor')
    return there ? there === box.value : !box.value?.closest('.beside-page')
  },
})
usePartKeys({
  name: 'In the text', at: () => (open.value ? box.value : null), later: 'Alt+E goes into the text. F1 there shows its keys.',
  lines: () => [
    ['Open the [[link]] the cursor is in', 'Ctrl+Enter'], ['Show what it leads to, and close that', 'Ctrl+Shift+Enter'],
    ...(props.readOnly ? [] : [
      ['Go on with a list, a checklist or a quote; on an empty line of it, end it', 'Enter'], ['A new line, and nothing more', 'Shift+Enter'],
      ['Put in a heading, a table, a checklist, code, a diagram, a callout, a file or a link by its name ([[ does that too): at the start of a line, and behind words with ↓', '/'],
      ['Tick the line, or take the tick off', 'Ctrl+.'], ['Make a task of a checklist’s line; Ctrl+Z right after it takes that back', 'Ctrl+Shift+.'], ['Bold, and not', 'Ctrl+B'], ['Italics, and not', 'Ctrl+I'],
      ['Move the line', 'Alt+ArrowUp | Alt+ArrowDown'], ['Copy the line', 'Shift+Alt+ArrowUp | Shift+Alt+ArrowDown'], ['Take the line out', 'Ctrl+Shift+K'],
      ['Line in, line out', 'Ctrl+] | Ctrl+['], ['Pick the next same word', 'Ctrl+D'], ['Undo what was typed', 'Ctrl+Z'], ['Type it again', 'Ctrl+Y'],
    ] as const),
    ['Copy the code the cursor is in', 'Ctrl+Shift+H'],
    [props.readOnly ? 'To the next cell of a table, and back' : 'To the next cell of a table, and behind the last to a new row; back', 'Tab | Shift+Tab'],
    ['Go to a line', 'Ctrl+Alt+G'], ['Leave it; in a table press Esc first', 'Tab'],
  ],
})
/** Put `to` where `was` stands, at `spot`; null when it doesn't any more. */
const swap = (spot: Cursor, was: string, to: string): Put | null => editor?.swap(spot, was, to) ?? null
const goToSpot = (spot: Cursor): void => editor?.goToSpot(spot)
const goToHead = (nth: number): void => editor?.goToHead(nth)
const staysPut = (change: () => Promise<void>): Promise<void> => (editor ? editor.staysPut(change) : change())
defineExpose({ focus, goTo, goToHead, goToSpot, staysPut, swap, todo: () => editor?.todo() ?? null, print })
</script>

<template>
  <section class="editor-side" aria-label="Text">
    <ErrorBox v-if="failure" :issue="failure" />
    <p v-else-if="!open" class="muted">Opening the text…</p>
    <LitBar v-if="open && lit && by" :text="by.text" :is-there="by.isThere" :lit="lit" :is-under="peeks" @step="editor?.stepLit($event)" @close="editor?.putOut()" />
    <div v-show="open" ref="box" class="editor" />
    <input ref="picker" type="file" multiple hidden tabindex="-1" aria-label="Files for the text" autocomplete="one-time-code" form="nowhere" @change="picked">
    <InText v-if="open" :id="keeper.id" :level="keeper.level" :fixed="readOnly ? fixed ?? 'It is read-only here' : null" :sight="sight" :given="given" :draw="(known: Known) => editor?.draw(known)" :seen="seen" @took="given = []" />
    <p v-if="waiting.length" class="muted" role="status">{{ waiting.length === 1 ? '1 file waits' : `${waiting.length} files wait` }} for that, and then the text shows {{ waiting.length === 1 ? 'it' : 'them' }}.</p>
    <p v-if="open && leftOut" class="muted small">{{ leftOut }}</p>
    <p v-if="open" class="muted small editor-foot">
      <template v-if="readOnly">Read-only here. Ctrl+F finds in the text what you type there with its marks, also in the middle of a word, in any case until you tick “match case”. Ctrl+Enter opens the [[link]] the cursor is in, and Ctrl+Shift+Enter shows what it leads to, as the pointer on it does.</template>
      <template v-else>Markdown, / puts in what you pick, and [[ links to anything by its name. Tab leaves the text (in a table press Esc first), Alt+E goes to it, and F1 shows its keys. Ctrl+F finds and replaces what you type there with its marks, also in the middle of a word, in any case until you tick “match case”; what a search found is lit as that search finds it, from the start of a word, without marks too. Ctrl+Enter opens the [[link]] the cursor is in, and Ctrl+Shift+Enter shows what it leads to, as the pointer on it does. Paste or drop a file, and the text shows it.</template>
    </p>
  </section>
</template>
