<script setup lang="ts">
// SQL to read and to edit, in the editor that documents have (`editor/editor.ts`): what it holds is
// the text to the letter, with each line's end. Its keys stand under it (`editor/box.ts` has them).
// Where a page runs it (`runs`), the lines a run would send have a bar: the words that are picked,
// else the statement at the cursor. Where it is typed in, it offers names (`editor/offers.ts`): the
// page says which ones it knows (`known`), and in a line under the box what they are of (`says`). What
// brings more of them has its place beside that line; at the dot of a table whose columns nobody has read the
// page is told that they are wanted (`wants`).
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { type Failure, failureOf } from '../api'
import type { At, Chosen, Part } from '../editor/box'
import type { Editor } from '../editor/editor'
import { openWhenLoaded, UNTAKEN } from '../editor/load'
import type { Known, ProfileTable } from '../editor/names'
import { sqlOf } from '../editor/sqlwords'
import { COLOURED_MAX } from '../editor/tokens'
import { goesOnIn, useKey, usePartKeys } from '../keys'
import { isTextAwaited, toText } from '../letters'
import { number, visible } from '../text'
import ErrorBox from './ErrorBox.vue'
import KeyHint from './KeyHint.vue'

const props = defineProps<{
  label: string; engine: string; readOnly?: boolean; runs?: boolean
  /** The names it offers besides SQL’s own words and those in the text. */
  known?: Known
  /** What it offers, when that is more than those. */
  says?: string
}>()
const emit = defineEmits<{
  /** What a run would send now; null when that is nothing, or the text is too long to say, and
   * undefined for a step of the cursor in such a text. */
  chooses: [now: Chosen | null | undefined]
  /** Its reader wants to go to the rows. */
  toRows: []
  /** The columns of that table are looked for; `asked`: with Ctrl+Space. */
  wants: [table: ProfileTable, asked: boolean]
}>()
const text = defineModel<string>({ required: true })
const box = useTemplateRef('box')
const failure = shallowRef<Failure | null>(null)
const open = ref(false)
const missed = ref(false)
const chosen = shallowRef<Chosen | null>(null)
let editor: Editor | null = null

/** Say what a run would send, once there is an editor to ask for it: it says so first while it is made. */
function choose(now: Chosen | null | undefined): void {
  chosen.value = now ?? null
  if (editor) emit('chooses', now)
}
onMounted(async () => {
  try {
    editor = await openWhenLoaded(() => box.value && {
      box: box.value, text: text.value, name: props.label, language: 'sql', engine: sqlOf(props.engine), readOnly: props.readOnly,
      chooses: props.runs ? choose : undefined, wants(table, asked) { emit('wants', table, asked) },
      typed({ changes }) {
        if (!editor) return
        let put = ''
        changes.iterChanges((_from, _to, _start, _end, its) => { put += its.toString() })
        text.value = goesOnIn(box.value) ? put : editor.text()
      },
      untaken(is) { missed.value = is },
    })
    open.value = !!editor
    if (props.known) editor?.names(props.known)
    if (props.runs) choose(chosen.value)
    await nextTick() // what is not shown yet takes no focus
    if (props.runs && isTextAwaited('rowsAndBack')) editor?.focus()
  } catch (error) {
    failure.value = failureOf(error)
  }
})
onBeforeUnmount(() => editor?.close())
watch(text, (now) => {
  if (!editor || editor.text() === now) return
  editor.show(now)
  if (props.runs && !chosen.value) emit('chooses', null) // it is another text, though of one so long nothing is said
}, { flush: 'post' })
watch(() => props.readOnly, (on) => editor?.fix(on))
watch(() => props.engine, (now) => editor?.written(sqlOf(now)))
watch(() => props.known, (now) => { if (now) editor?.names(now) })

const TAKEN = [['Ctrl+Space', 'offers names'], ['Ctrl+/', 'comments lines in and out'], ['Ctrl+]', 'moves lines in'], ['Ctrl+[', 'moves them out']] as const
usePartKeys({
  name: 'In the SQL', at: () => box.value, later: `${props.runs ? 'F6' : 'Tab'} goes into the SQL. F1 there shows its keys.`,
  lines: () => [
    ...(props.readOnly ? [] : [
      ['Offer names', 'Ctrl+Space'], ['Mark a name', 'ArrowDown | ArrowUp'], ['Take the marked name', 'Enter | Tab'], ['Close the list of names', 'Esc'],
      ['Comment, or not', 'Ctrl+/'], ['Line in, line out', 'Ctrl+] | Ctrl+['], ['Undo what was typed', 'Ctrl+Z'], ['Type it again', 'Ctrl+Y'],
    ] as const),
    ['Find in it', 'Ctrl+F'], ['Pick the next same word', 'Ctrl+D'], ['Go to a line', 'Ctrl+Alt+G'], [props.readOnly ? 'Leave it' : 'Leave it, when no name is marked', 'Tab'],
  ],
})
const ROWS = 'goes to the rows and back'
const isIn = () => box.value === document.activeElement
useKey(() => (props.runs ? 'rowsAndBack' : undefined), () => {
  if (isIn()) emit('toRows')
  else if (editor) editor.focus()
  else if (!failure.value) toText('rowsAndBack')
}, { does: () => (isIn() ? 'To the rows' : 'Into the SQL'), enabled: () => !failure.value })
const runsWhat = computed(() => {
  const now = chosen.value
  if (!now) return 'runs the statement at the cursor, or the words you pick'
  const [first, last] = now.lines
  const at = first === last ? `line ${first}` : `lines ${first} to ${last}`
  if (now.many > 1) return `runs one statement at a time, and ${now.many} are picked`
  return `runs ${now.picked ? 'the picked text only' : now.of > 1 ? `statement ${now.no} of ${now.of}` : 'the statement'}, ${at}`
})
const said = computed(() => {
  const runs = props.runs ? [['Ctrl+Enter', runsWhat.value], ['F6', ROWS]] : []
  const keys = [...runs.slice(0, 1), ...(props.readOnly ? [] : TAKEN), ...runs.slice(1)]
  return keys.length ? [...keys, ['Tab', props.readOnly ? 'leaves the box' : 'takes the marked name, else leaves the box']] : []
})
/** What Ctrl+Space has to offer. */
const offered = computed(() => {
  const { length } = text.value
  if (length > COLOURED_MAX && text.value.replaceAll('\r\n', '\n').length > COLOURED_MAX) return `No names are offered: the text is over ${number(COLOURED_MAX)} letters long`
  return props.says ?? 'SQL words, and the names in the text'
})

defineExpose({
  focus: () => editor?.focus(),
  /** Offer names at the cursor, as Ctrl+Space does. */
  offer: () => editor?.offer(),
  /** What a run would send now; null when there is no editor. */
  part: (): Part | null => editor?.part() ?? null,
  sends: (part: Part) => editor?.sends(part),
  wrong: (at: At): number | null => editor?.wrong(at) ?? null,
})
</script>

<template>
  <ErrorBox v-if="failure" :issue="failure" />
  <p v-else-if="!open" class="muted">Opening the text…</p>
  <p v-if="missed" class="unkept" role="alert">{{ UNTAKEN }}.</p>
  <div v-show="open" ref="box" class="sql" :class="{ 'is-fixed': readOnly }" />
  <div v-if="open && said.length" class="sql-keys" role="group" :aria-label="`Keys of ${visible(label)}`">
    <span v-for="[keys = '', does] in said" :key="keys"><KeyHint :keys="keys" said /> {{ does }}</span>
  </div>
  <div v-if="open && !readOnly" class="sql-names"><span>{{ offered }}</span><slot name="names" /></div>
</template>
