<script setup lang="ts">
// A field for a tag, or for several with commas between them (`several`), which offers those there are while one
// is typed (`tagged.ts`). The arrows walk them and Enter takes the one that is marked. None is by itself: a tag
// that nobody has yet is made by its name, and Enter is the form's then.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import MarkedText from '../../components/MarkedText.vue'
import { usePartKeys } from '../../keys'
import { marked, wordsOf } from '../../marks'
import { usePicker } from '../../picker'
import { number } from '../../text'
import { askTags, type Known, offered, partAll, partAt, spelled, tagsIn } from './tagged'

const props = defineProps<{
  level: string; label: string
  several?: boolean
  placeholder?: string
  maxlength?: number
  readonly?: boolean
  /** The only ones to offer: those that can be taken off. */
  among?: readonly string[] | null
  /** Those that are not offered, as what it is for has them. */
  had?: readonly string[]
  /** The list opens above the field. */
  up?: boolean
}>()
const text = defineModel<string>({ required: true })
const emit = defineEmits<{ /** Enter, with none of the list marked. */ enter: [] }>()
const SHOWN = 8

const known = shallowRef<Known[]>([])
let isAsked = false
/** Asked for once somebody is about to type one. When that fails nothing is offered, and a tag is typed whole. */
async function ask(): Promise<void> {
  if (isAsked) return
  isAsked = true
  known.value = await askTags(props.level).catch(() => { isAsked = false; return [] })
}

const box = useTemplateRef('box')
const [open, at] = [ref(false), ref(0)]
const partOf = (value: string) => (props.several ? partAt(value, at.value) : partAll(value))
const part = computed(() => partOf(text.value))
const others = computed(() => [...props.had ?? [], ...props.several ? tagsIn(`${text.value.slice(0, part.value.from)},${text.value.slice(part.value.to)}`) : []])
const from = computed(() => props.among?.map((tag) => ({ tag, artifacts: 0 })) ?? known.value)
const found = computed(() => offered(from.value, part.value.typed, others.value))
const picks = computed(() => (open.value ? found.value.slice(0, SHOWN).map((tag) => ({ key: tag, quiet: true })) : []))
const { id, chosen, active, optionId, move } = usePicker(() => picks.value, () => true)
/** What is typed is there already, and nothing else begins so: there is nothing to offer. */
const isShown = computed(() => picks.value.length > 0 && !(picks.value.length === 1 && picks.value[0]?.key === part.value.typed))

function typed(event: Event): void {
  const { value, selectionStart } = event.target as HTMLInputElement
  text.value = value
  at.value = selectionStart ?? value.length
  chosen.value = null
  open.value = !!partOf(value).typed // what the field is given comes back a moment later
}
async function walk(step: 1 | -1): Promise<void> {
  if (props.readonly) return
  if (!open.value) {
    await ask()
    at.value = box.value?.selectionStart ?? text.value.length
    open.value = true
  }
  await move(step)
}
/** The text with `tag` in the place of what is typed at the cursor, and where the cursor goes then. */
function given(tag: string): [text: string, cursor: number] {
  const { from: start, to } = part.value
  const before = text.value.slice(0, start)
  const its = `${before && !before.endsWith(' ') ? `${before} ` : before}${tag}`
  return [its + text.value.slice(to), its.length]
}
async function take(tag: string): Promise<void> {
  const [now, cursor] = given(tag)
  text.value = now
  shut()
  await nextTick()
  box.value?.focus()
  box.value?.setSelectionRange(cursor, cursor)
}
function shut(): void {
  open.value = false
  chosen.value = null
}
/** What was typed is another spelling of one there is: it is that one, before anything is done with it. */
function settle(now = text.value): void {
  shut()
  const its = spelled(from.value, now)
  if (!props.readonly && its !== text.value) text.value = its
}
function enter(event: KeyboardEvent): void {
  if (event.isComposing) return // it ends a word that an input method makes
  const isMarked = isShown.value && !!active.value
  if (event.ctrlKey || event.metaKey || event.altKey) { // the form's, or the page's: with the one that is marked
    return settle(isMarked && active.value ? given(active.value.key)[0] : undefined)
  }
  if (!isMarked || !active.value) {
    settle()
    return emit('enter')
  }
  event.preventDefault()
  event.stopPropagation()
  void take(active.value.key)
}
function escape(event: KeyboardEvent): void {
  if (!isShown.value) return
  event.preventDefault()
  event.stopPropagation()
  shut()
}
usePartKeys({
  name: 'In the tags', at: () => box.value, later: 'The arrows walk the tags there are, from the field for one.',
  lines: () => [['Walk the tags', 'ArrowUp | ArrowDown'], ...(isShown.value && active.value ? [['Take it', 'Enter'] as const] : [])],
})
defineExpose({ focus: () => box.value?.focus() })
</script>

<template>
  <span class="picker tag-field" :class="{ up }">
    <input
      ref="box" :value="text" type="text" class="line" role="combobox" aria-autocomplete="list" autocomplete="one-time-code" form="nowhere"
      :aria-label="label" :placeholder="placeholder" :maxlength="maxlength ?? 100" :readonly="readonly" :data-between="several ? ', ' : undefined"
      :aria-expanded="isShown" :aria-controls="`${id}-list`" :aria-activedescendant="isShown ? optionId(active) : undefined"
      @focus="ask" @input="typed" @blur="settle()" @keydown.down.exact.prevent="walk(1)" @keydown.up.exact.prevent="walk(-1)" @keydown.enter="enter" @keydown.esc.exact="escape"
    >
    <span v-if="isShown" :id="`${id}-list`" class="picker-list" role="listbox" :aria-label="label">
      <span
        v-for="one in picks" :id="optionId(one)" :key="one.key" class="palette-pick" role="option" :aria-selected="one === active"
        @mousedown.prevent @click="take(one.key)"
      ><span class="palette-label">#<MarkedText :pieces="marked(one.key, wordsOf(part.typed))" /></span></span>
      <span v-if="found.length > picks.length" class="palette-none">{{ number(found.length - picks.length) }} more begin so: type on.</span>
    </span>
  </span>
</template>
