<script setup lang="ts">
// The text of a template in its editor, with what is put into it by a button: the words that are
// filled in, and its sections, each moved with what is under it. All of that is typing: Ctrl+Z takes
// it back, and nothing is kept as the template before Save.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { type Failure, failureOf } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import type { Editor } from '../../editor/editor'
import { openWhenLoaded, UNTAKEN } from '../../editor/load'
import type { Focusable } from '../../focus'
import { useKey, usePartKeys } from '../../keys'
import { isTextAwaited, toText } from '../../letters'
import { changed } from '../../notices'
import { visible } from '../../text'
import { useTextFind } from '../../textfind'
import { type Change, changedBy, FILL_INS, type FillIn, headingAt, moved, putIn, type Section, sectionsOf, without, withOneMore } from './rules'
import type { Working } from './working'

const props = defineProps<{ working: Working; name: string }>()
const fixed = computed(() => props.working.fixed)
const text = defineModel<string>({ required: true })
const box = useTemplateRef('box')
const list = useTemplateRef('list')
const addButton = useTemplateRef<Focusable>('addButton')
const failure = shallowRef<Failure | null>(null)
const open = ref(false)
const missed = ref(false)
let editor: Editor | null = null

const { find, findIfAsked } = useTextFind(() => box.value, () => editor)
useKey(() => 'find', find, { does: () => 'Find in the text', enabled: () => !failure.value }) // the browser's, when the text never comes
onMounted(async () => {
  try {
    editor = await openWhenLoaded(() => box.value && {
      box: box.value, text: text.value, name: `Text of the ${props.name} template`, readOnly: !!fixed.value,
      typed() { if (editor) text.value = editor.text() }, untaken(is) { missed.value = is }, moves: moveHere, pageFinds: true,
    })
  } catch (error) {
    failure.value = failureOf(error)
  }
  if (!editor) return
  if (editor.text() !== text.value) editor.show(text.value) // it came while the editor was loaded
  open.value = true
  await nextTick() // what is not shown yet takes no focus
  if (!findIfAsked() && isTextAwaited('intoText')) editor?.focus()
})
onBeforeUnmount(() => {
  editor?.close()
  editor = null // what a notice still does is done to the draft
})
watch(text, (now) => { if (editor && editor.text() !== now) editor.show(now) }, { flush: 'post' })
watch(fixed, (why) => editor?.fix(!!why))
const cannot = computed(() => fixed.value ?? (open.value ? null : 'The text is being opened'))

const put = (change: Change) => { editor?.put(change.insert, change); editor?.focus() }
const fillIn = (one: FillIn) => { editor?.put(`{{${one}}}`); editor?.focus() }
const sections = computed(() => sectionsOf(text.value))
const nameOf = (section: Section) => visible(section.title) || 'No name yet'
/** Move the section `at`; whether there is one. */
function move(at: number, by: -1 | 1): boolean {
  const change = moved(text.value, at, by)
  if (change) editor?.put(change.insert, change)
  return at >= 0
}
/** The focus goes to the button `which` of the line `at`, once that is drawn. */
async function goOn(at: number, which: number): Promise<void> {
  await nextTick()
  const line = list.value?.children[at]
  ;(line?.querySelectorAll('button')[which] ?? addButton.value)?.focus()
}
/** By its button, which goes along: a second press moves it on. */
function moveBy(at: number, by: -1 | 1): void {
  move(at, by)
  void goOn(at + by, by < 0 ? 1 : 2)
}
/** Alt with an arrow, on a heading of the text. */
function moveHere(by: -1 | 1): boolean {
  return !fixed.value && !!editor && move(headingAt(editor.text(), editor.place().cursor), by)
}
function takeOut(at: number): void {
  const [section, change, before] = [sections.value[at], without(text.value, at), text.value]
  if (!section || !change || !editor) return
  editor.put(change.insert, change)
  void goOn(Math.min(at, sections.value.length - 2), 0) // what is typed is drawn after this
  const after = changedBy(before, change)
  const { working } = props
  changed(`Took out “${nameOf(section)}”. Save to keep it so.`, working.undoing(() => {
    const there = editor ? editor.text() : working.now.text
    const back = there === after
      ? { from: change.from, to: change.from + change.insert.length, insert: before.slice(change.from, change.to), cursor: change.from }
      : putIn(there, at, before.slice(section.from, section.to))
    if (editor) editor.put(back.insert, back)
    else working.type({ ...working.now, text: changedBy(there, back) })
    return undefined
  }))
}
const goTo = (section: Section) => { editor?.put('', { from: section.from, to: section.from, cursor: section.from }); editor?.focus() }

const focus = () => { if (editor) editor.focus(); else if (!failure.value) toText() }
useKey(() => 'intoText', focus, { does: () => (box.value === document.activeElement ? '' : 'Into the text'), enabled: () => !failure.value })
usePartKeys({
  name: 'In the text', at: () => (open.value ? box.value : null), later: 'Alt+E goes into the text. F1 there shows its keys.',
  lines: () => [
    ...(fixed.value ? [] : [
      ['Move the line, or on a ## heading its section', 'Alt+ArrowUp | Alt+ArrowDown'], ['Copy the line', 'Shift+Alt+ArrowUp | Shift+Alt+ArrowDown'], ['Take the line out', 'Ctrl+Shift+K'],
      ['Line in, line out', 'Ctrl+] | Ctrl+['], ['Pick the next same word', 'Ctrl+D'], ['Undo what was typed', 'Ctrl+Z'], ['Type it again', 'Ctrl+Y'],
    ] as const),
    ['Go to a line', 'Ctrl+Alt+G'], ['Leave it', 'Tab'],
  ],
})
defineExpose({ put, focus })
</script>

<template>
  <section class="card template-text" aria-label="The template">
    <div class="row">
      <h2 class="grow">The template</h2>
      <div v-if="!fixed" class="row tight" role="group" aria-label="Fill in when it is made">
        <span class="muted small">Fill in when it is made:</span>
        <KeyButton v-for="(says, one) in FILL_INS" :key="one" alike small :unavailable="cannot" @press="fillIn(one)"><span class="mono" :title="says">{{ one }}</span></KeyButton>
      </div>
    </div>
    <ErrorBox v-if="failure" :issue="failure" />
    <p v-else-if="!open" class="muted">Opening the text…</p>
    <p v-if="missed" class="unkept" role="alert">{{ UNTAKEN }}.</p>
    <div v-show="open" ref="box" class="editor" />
    <p v-if="open" class="muted small">
      <template v-if="fixed">Read-only here. Ctrl+F finds in the text.</template>
      <template v-else>Markdown, and / puts in what you pick. A line that begins with ## is a section. Tab leaves the text (in a table press Esc first), Alt+E goes to it, and F1 shows its keys. On a ## line, Alt with ↑ or ↓ moves its section.</template>
    </p>
    <div class="row"><h2 class="grow">Its sections</h2><KeyButton v-if="!fixed" ref="addButton" act="addSection" small :unavailable="cannot" @press="put(withOneMore(text))">Add a section</KeyButton></div>
    <ol v-if="sections.length" ref="list" class="template-parts" aria-label="Its sections">
      <li v-for="(section, at) in sections" :key="`${at} ${section.title}`">
        <KeyButton alike look="bare" class="line-link grow" :unavailable="open ? null : cannot" @press="goTo(section)">{{ nameOf(section) }}</KeyButton>
        <template v-if="!fixed">
          <KeyButton alike small look="icon" :label="`Move ${nameOf(section)} up`" :unavailable="cannot ?? (at ? null : 'It is the first')" @press="moveBy(at, -1)">↑</KeyButton>
          <KeyButton alike small look="icon" :label="`Move ${nameOf(section)} down`" :unavailable="cannot ?? (at < sections.length - 1 ? null : 'It is the last')" @press="moveBy(at, 1)">↓</KeyButton>
          <KeyButton alike small look="icon" :label="`Take out ${nameOf(section)}`" :unavailable="cannot" @press="takeOut(at)">×</KeyButton>
        </template>
      </li>
    </ol>
    <p v-else class="muted">It has none: a new one starts with this text alone.</p>
  </section>
</template>
