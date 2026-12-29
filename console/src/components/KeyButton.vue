<script setup lang="ts">
// The one button of the console. It names its act, and has the act's key (`acts.ts`), which it shows
// and which presses it from anywhere on the page; one of many `alike` (a button in each row of a
// table), or one whose act has no key, is reached with Tab and pressed with Enter, which it shows
// while it has the focus; one in each row (`in-row`) has its act's key while its row has the focus.
import { computed, onBeforeUnmount, ref, useTemplateRef, watch } from 'vue'
import { type Act, ACTS } from '../acts'
import { followPressed } from '../focus'
import { ariaKeys, doing, useActOf, useKey } from '../keys'
import { useRead } from '../moment'
import KeyHint from './KeyHint.vue'

type Keyed = { act: Act; alike?: never; inRow?: never } | { alike: true; act?: never; inRow?: never }
  /** One in each row of a list: the key of this act presses that of the row with the focus (`inRow` in
   * `rows.ts`), where it shows. */
  | { inRow: Act; act?: never; alike?: never }
const props = withDefaults(defineProps<
  Keyed & {
    look?: 'plain' | 'main' | 'danger' | 'danger-main' | 'icon' | 'link' | 'segment' | 'search' | 'chip' | 'head' | 'bare'
    /** Its name, for a button that shows only an icon; it shows in the tip too. */
    label?: string
    /** Why it can't be pressed now: it stays where it is, and says so. */
    unavailable?: string | null
    /** For one that switches something on and off: pressed again, it takes that back. */
    on?: boolean
    /** For one of several places or views: this is the one that shows. */
    current?: boolean
    small?: boolean
    /** The key shows in a tip, not in the button. */
    tip?: boolean
    /** When its key presses it: always, when it is left out. A click does at any time. */
    keyWhen?: () => boolean
    /** What its key does at once, where a click asks for more first: in the middle of a word that
     * an input method makes, too. */
    byKey?: () => void
    /** Its key works whatever is open over the page, as quick capture's does. */
    anywhere?: boolean
  }
>(), {
  // Vue makes a boolean that is left out false, and every button would say it is a switch
  on: undefined, look: 'plain',
})
const emit = defineEmits<{ press: [] }>()

const TOLD_MS = 5000
const button = useTemplateRef('button')
const act = useActOf(() => props.act)
const keys = computed(() => act.value && ACTS[act.value])
const rowKeys = computed(() => props.inRow && ACTS[props.inRow])
const keyInTip = computed(() => props.tip || !!props.label)
const isRead = useRead(() => props.act, () => !props.unavailable)
const pressed = followPressed(() => button.value)
const press = () => {
  if (props.unavailable || !isRead()) return
  if (props.act === 'tryAgain' || props.act === 'showMore') pressed()
  doing(props.act)
  emit('press')
}
/** Its key was pressed while it can't be: the tip with the reason shows for a moment, as it does under the mouse. */
const isTold = ref(false)
let untold: number | undefined
const refuse = () => {
  if (!props.unavailable) return false
  button.value?.scrollIntoView({ block: 'nearest' })
  isTold.value = true
  clearTimeout(untold)
  untold = window.setTimeout(() => { isTold.value = false }, TOLD_MS)
  return true
}
watch(() => props.unavailable, () => { isTold.value = false })
onBeforeUnmount(() => { clearTimeout(untold) })
useKey(() => act.value, () => (props.byKey ?? press)(), { refuse, anywhere: props.anywhere, inWord: !!props.byKey, enabled: () => !props.unavailable && (props.keyWhen?.() ?? true), button: () => button.value })
defineExpose({ focus: () => button.value?.focus(), hasFocus: () => !!button.value && button.value === document.activeElement })
</script>

<template>
  <button
    ref="button" type="button" class="button" :class="[look, { small, told: isTold }]"
    :aria-label="label" :aria-disabled="unavailable ? 'true' : undefined"
    :aria-pressed="on" :aria-current="current || undefined"
    :data-act="inRow" :aria-keyshortcuts="keys || rowKeys ? ariaKeys(keys ?? rowKeys ?? '') : undefined" @click="press"
  >
    <slot />
    <KeyHint v-if="alike || (props.act && !act)" class="focused" keys="Enter" />
    <KeyHint v-else-if="rowKeys" class="focused in-row" :keys="rowKeys" />
    <KeyHint v-else-if="keys && !keyInTip" :keys="keys" />
    <span v-if="keyInTip || unavailable" class="tip" :role="isTold ? 'alert' : undefined">{{ unavailable || label }} <KeyHint v-if="keys && keyInTip" :keys="keys" /></span>
  </button>
</template>
