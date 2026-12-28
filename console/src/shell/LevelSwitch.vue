<script setup lang="ts">
// The levels to go to: in a row while the header has the room for it, else as one button with a list. The row
// is laid out in any case, out of sight and reach while it is the one button: it says how wide it would be,
// and its levels have their keys.
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import KeyButton from '../components/KeyButton.vue'
import LevelSquare from '../components/LevelSquare.vue'
import PopList from '../components/PopList.vue'
import { labelOf, type Level, levelNamed } from '../levels'
import { narrow } from '../menu'
import { visible } from '../text'
import { toneOf } from '../tones'
import ArchivedLevels from './ArchivedLevels.vue'
import ArchivedSince from './ArchivedSince.vue'
import LevelButton from './LevelButton.vue'

/** `width`: of the header, in px. */
const props = defineProps<{ levels: readonly Level[]; level: string | null; width: number }>()
const emit = defineEmits<{ go: [level: string | null] }>()

const isArchived = ({ status }: Level) => status !== 'active'
/** Those that stand in the row: an archived one only while it is open. */
const inRow = computed(() => props.levels.filter((one) => !isArchived(one) || one.name === props.level))
const active = computed(() => props.levels.filter((one) => !isArchived(one)))
const archived = computed(() => props.levels.filter(isArchived))

const REST = 720 // px, for the other buttons, a field that says what it is, and what runs
const LEAST = 1010 // px of a header that has a row at all
const row = useTemplateRef('row')
const needs = ref(0)
/** From its first level to its last: the row itself is as wide as the header while it is out of sight. */
function lengthOf(box: HTMLElement): number {
  const [first, last] = [box.firstElementChild, box.lastElementChild].map((one) => one?.getBoundingClientRect())
  return first && last ? last.right - first.left : 0
}
watch([inRow, archived, () => props.width], () => { needs.value = row.value ? lengthOf(row.value) : 0 }, { flush: 'post', immediate: true })
const isOne = computed(() => narrow.value || props.width <= LEAST || needs.value + REST > props.width)

/** The level one is in; null in Global, and undefined for one that there is none of. */
const here = computed(() => (props.level === null ? null : levelNamed(props.level)))
const name = computed(() => (props.level === null ? 'Global' : visible(labelOf(props.level))))
const open = ref(false)
const button = useTemplateRef('button')
const single = useTemplateRef('single')
// what takes the place of the other has its focus
watch(isOne, async (is) => {
  const had = (is ? row : single).value?.contains(document.activeElement)
  open.value = false
  await nextTick()
  if (had) (is ? button.value : row.value?.querySelector<HTMLElement>('[aria-current=true]') ?? row.value?.querySelector('button'))?.focus({ preventScroll: true })
})
function close(back: boolean): void {
  open.value = false
  if (back) button.value?.focus()
}
function go(level: string | null): void {
  close(true)
  emit('go', level)
}
</script>

<template>
  <div ref="row" class="segments" :class="{ unseen: isOne }" role="group" aria-label="Level" :inert="isOne || undefined">
    <LevelButton v-for="one in inRow" :key="one.name" :of="one" in-row :current="one.name === level" @go="(to) => emit('go', to)">
      <span v-if="isArchived(one)" class="muted">{{ visible(one.status) }}</span>
    </LevelButton>
    <ArchivedLevels v-if="archived.length" :levels="archived" :current="level" @go="(to) => emit('go', to)" />
    <LevelButton :of="null" in-row :current="level === null" @go="(to) => emit('go', to)" />
  </div>
  <div v-if="isOne" ref="single" class="pop">
    <KeyButton ref="button" alike class="one-level" :class="toneOf(here)" :label="`Level: ${name}`" :aria-expanded="open" @press="open = !open">
      <LevelSquare v-if="here !== undefined" :of="here" /><span class="level-name">{{ name }}</span>
      <span v-if="here && isArchived(here)" class="muted">{{ visible(here.status) }}</span><span aria-hidden="true">▾</span>
    </KeyButton>
    <PopList v-if="open" name="Levels" @close="close">
      <LevelButton v-for="one in active" :key="one.name" :of="one" :current="one.name === level" @go="go" />
      <LevelButton :of="null" :current="level === null" @go="go" />
      <template v-if="archived.length">
        <div class="pop-name">Archived</div>
        <LevelButton v-for="one in archived" :key="one.name" :of="one" :current="one.name === level" @go="go"><ArchivedSince :of="one" /></LevelButton>
      </template>
    </PopList>
  </div>
</template>
