<script setup lang="ts">
// Several of a list, as check boxes: none ticked is all of them. The key of its act goes to the first.
import { inject, useId, useTemplateRef } from 'vue'
import type { Act } from '../acts'
import { useKey } from '../keys'
import { SHOW_FILTERS } from '../pageroom'
import { number, visible } from '../text'
import type { Choice } from './ChoiceRow.vue'
import KeyHint from './KeyHint.vue'

const props = defineProps<{
  name: string; act: Act; choices: Choice[]
  /** What ticking one does, when its name doesn't say it. */
  note?: string
}>()
const told = useId()
/** Those that are ticked. */
const chosen = defineModel<string[]>({ required: true })
defineSlots<{ default?: (one: { choice: Choice }) => unknown }>()

const box = useTemplateRef('box')
const show = inject(SHOW_FILTERS, null)
useKey(() => props.act, async () => {
  await show?.()
  box.value?.querySelector('input')?.focus()
}, { does: () => `To ${props.name.toLowerCase()}` })
const toggle = (value: string) => {
  chosen.value = chosen.value.includes(value) ? chosen.value.filter((one) => one !== value) : [...chosen.value, value]
}
</script>

<template>
  <div ref="box" class="choices" role="group" :aria-label="name" :aria-describedby="note ? told : undefined">
    <div class="choices-name"><span>{{ name }}</span><KeyHint :act="act" /></div>
    <p v-if="note" :id="told" class="muted small choices-note">{{ note }}</p>
    <label v-for="choice in choices" :key="choice.value" class="choice ticked">
      <input type="checkbox" :checked="chosen.includes(choice.value)" @change="toggle(choice.value)">
      <slot :choice="choice" />
      <span class="choice-label grow">{{ visible(choice.label) }}</span>
      <span v-if="choice.count !== undefined" class="count">{{ number(choice.count) }}</span>
    </label>
  </div>
</template>
