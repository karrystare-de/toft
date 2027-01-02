<script setup lang="ts">
// The notice of the last change, with Undo when it can be undone (`changed` in notices.ts), and
// with what may come next. Ctrl+Z and Alt+Z take back the last changes when it is gone, too. It is in
// the dialog that is open over the page, while there is one: the page behind that takes no press and
// no key.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { focusIfLost } from '../focus'
import { footMoved } from '../foot'
import { isTyping, useKey, useKeysAnywhere } from '../keys'
import { onTop } from '../modal'
import { actNow, hide, hold, labelOn, notice, wordsOn } from '../notices'
import { askAgain } from '../poll'
import { visible } from '../text'
import { plainly } from '../time'
import { undoNow } from '../undoing'
import KeyButton from './KeyButton.vue'
import SaidWords from './SaidWords.vue'
import WarningList from './WarningList.vue'

/** The level the page is in; null in Global. */
const props = defineProps<{ level: string | null }>()
const undo = () => void undoNow(props.level, askAgain)
/** What it says on this page: a level's own names are said in that level alone. */
const words = computed(() => notice.value && wordsOn(notice.value, props.level))
useKeysAnywhere()
// the notice's own button has Ctrl+Z while it shows it. Alt+Z switches a Vietnamese keyboard, also in
// the middle of a word: in a field it takes back no more than what the reader sees. Nor does either in
// a dialog, which hides what else was changed
const isFree = () => !onTop.value && !isTyping()
const does = () => 'Undo the last change'
// where Ctrl+Z is the field's own the button names no key: what it shows works where the cursor is
const typing = ref(isTyping())
const hasKey = computed(() => !!notice.value?.undo && !typing.value)
useKey(() => (hasKey.value ? undefined : 'undo'), undo, { enabled: isFree, does })
useKey(() => 'undoToo', undo, { enabled: () => !!notice.value?.undo || isFree(), does })

// a notice goes with the button that was pressed in it: the focus is then where it was before
const box = useTemplateRef('box')
let before: HTMLElement | null = null
function entered({ relatedTarget }: FocusEvent): void {
  hold('focus', true)
  if (relatedTarget instanceof Node && box.value?.contains(relatedTarget)) return
  const had = relatedTarget as HTMLElement | null
  before = had?.shadowRoot?.querySelector<HTMLElement>('[contenteditable=true]') ?? had // an editor's text
}
function gone({ relatedTarget }: FocusEvent): void {
  if (!(relatedTarget instanceof Node && box.value?.contains(relatedTarget))) hold('focus', false)
}
watch(notice, async () => {
  if (!box.value?.contains(document.activeElement)) return
  await nextTick()
  focusIfLost(before)
  focusIfLost(document.querySelector<HTMLElement>('#main')) // that one is gone, or takes no focus itself
})

// it is read out by a place that is always there: what comes with its own words may not be heard. Once,
// and without its buttons: on a page of another level again only when it says something else there
const said = computed(() => {
  if (!notice.value || notice.value.quiet) return null
  const { act, failed } = notice.value
  const { text = '', hint, warnings } = words.value ?? {}
  const parts = [text, hint, ...(warnings ?? []).map(({ message }) => message), act && `Alt+D: ${labelOn(act, props.level)}.`]
  return { text: visible(plainly(parts.filter(Boolean).join(' '))), failed, of: notice.value }
})
let times = 0
const read = shallowRef<{ text: string; failed?: boolean; times: number } | null>(null)
watch(said, (now, before) => {
  // another notice in the same words is said again
  if (now?.of === before?.of && now?.text === before?.text) return
  // the key that takes it back is another one for who types, as it is read
  const undo = now?.of.undo && (isTyping() ? ' It can be undone.' : ' Ctrl+Z takes it back.')
  read.value = now && { text: `${now.text}${undo ?? ''}`, failed: now.failed, times: times += 1 }
}, { flush: 'sync', immediate: true })

// it is at the bottom, but not over the line that is typed in
const up = ref(false)
/** Where the reader types: the line of the cursor in a text, or the field. */
function typedAt(): DOMRect | null {
  if (!isTyping()) return null
  const at = document.activeElement as HTMLElement
  const line = at.shadowRoot?.querySelector('.cm-activeLine') // an editor, which is as tall as its page
  if (!line) return at.getBoundingClientRect()
  // one line of a text is a whole paragraph on the page. Not every browser tells the row of the cursor
  const chosen = (at.shadowRoot as { getSelection?: () => Selection | null }).getSelection?.()
  const cursor = chosen?.rangeCount ? chosen.getRangeAt(0).getClientRects()[0] : undefined
  return cursor ?? line.getBoundingClientRect()
}
function giveWay(): void {
  const [typed, mine] = [typedAt(), box.value?.querySelector('.notice')?.getBoundingClientRect()]
  if (!mine) return
  const isOver = (one: DOMRect) => one.bottom > mine.top && one.top < mine.bottom && one.right > mine.left && one.left < mine.right
  // the buttons that stay at the foot of the window: it would hide what they do next
  if ([...document.querySelectorAll('[data-foot]')].some((one) => isOver(one.getBoundingClientRect()))) up.value = true
  // to the other end from what is typed in: one as tall as the page would send it to and fro with each letter
  else if (typed && isOver(typed)) up.value = typed.top + typed.bottom > window.innerHeight
}
watch(notice, async (now) => {
  typing.value = isTyping()
  up.value = false
  if (!now) return
  await nextTick()
  giveWay()
})
const WHEN = ['focusin', 'focusout', 'input'] as const
function look(): void {
  void nextTick(() => {
    typing.value = isTyping()
    if (notice.value) giveWay()
  })
}
watch(footMoved, look)
onMounted(() => { for (const what of WHEN) document.addEventListener(what, look) })
onBeforeUnmount(() => { for (const what of WHEN) document.removeEventListener(what, look) })
</script>

<template>
  <Teleport :to="onTop ?? 'body'" :disabled="!onTop">
    <div v-for="failed in [false, true]" :key="String(failed)" class="hidden" :aria-live="failed ? 'assertive' : 'polite'" aria-atomic="true">
      <span v-if="read && !!read.failed === failed" :key="read.times">{{ read.text }}</span>
    </div>
    <div ref="box" class="notice-place" :class="{ up }" @focusin="entered" @focusout="gone">
      <div v-if="notice" class="notice" :class="{ failed: notice.failed }" role="group" aria-label="Notice" @mouseenter="hold('mouse', true)" @mouseleave="hold('mouse', false)">
        <span class="notice-said">
          <SaidWords :text="words?.text ?? ''" />{{ ' ' }}
          <span v-if="words?.hint" class="notice-hint"><SaidWords :text="words.hint" /></span>
          <WarningList :warnings="words?.warnings ?? []" />
        </span>
        <KeyButton v-if="notice.act" act="noticeAct" look="link" @press="actNow">{{ labelOn(notice.act, level) }}</KeyButton>
        <KeyButton v-if="notice.undo" v-bind="hasKey ? { act: 'undo' } : { alike: true }" look="link" :key-when="() => !isTyping()" @press="undo">Undo</KeyButton>
        <KeyButton act="hideNotice" look="link" @press="hide">Hide</KeyButton>
      </div>
    </div>
  </Teleport>
</template>
