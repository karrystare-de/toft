<script setup lang="ts">
// The one button of the console. It names its act, and has the act's key (`acts.ts`), which it shows
// and which presses it from anywhere on the page; one of many `alike` (a button in each row of a
// table), or one whose act has no key, is reached with Tab and pressed with Enter, which it shows
// while it has the focus.
import { computed, useTemplateRef } from 'vue'
import { type Act, ACTS } from '../acts'
import { ariaKeys, useKey } from '../keys'
import { useRead } from '../moment'
import KeyHint from './KeyHint.vue'

type Keyed = { act: Act; alike?: never } | { alike: true; act?: never }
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
  }
>(), {
  // Vue makes a boolean that is left out false, and every button would say it is a switch
  on: undefined, look: 'plain',
})
const emit = defineEmits<{ press: [] }>()

const button = useTemplateRef('button')
const keys = computed(() => props.act && ACTS[props.act])
const keyInTip = computed(() => props.tip || !!props.label)
const isRead = useRead(() => props.act, () => !props.unavailable)
const press = () => {
  if (!props.unavailable && isRead()) emit('press')
}
useKey(() => props.act, () => (props.byKey ?? press)(), { inWord: !!props.byKey, enabled: () => !props.unavailable && (props.keyWhen?.() ?? true), button: () => button.value })
defineExpose({ focus: () => button.value?.focus() })
</script>

<template>
  <button
    ref="button" type="button" class="button" :class="[look, { small }]"
    :aria-label="label" :aria-disabled="unavailable ? 'true' : undefined"
    :aria-pressed="on" :aria-current="current || undefined"
    :aria-keyshortcuts="keys ? ariaKeys(keys) : undefined" @click="press"
  >
    <slot />
    <KeyHint v-if="alike" class="focused" keys="Enter" />
    <KeyHint v-else-if="keys && !keyInTip" :keys="keys" />
    <span v-if="keyInTip || unavailable" class="tip">{{ unavailable || label }} <KeyHint v-if="keys && keyInTip" :keys="keys" /></span>
  </button>
</template>
