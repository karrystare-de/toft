<script setup lang="ts">
// One of several, as radio buttons: the arrows move between them, and the key of its act goes to it.
import { inject, useId, useTemplateRef } from 'vue'
import type { Act } from '../acts'
import { useKey } from '../keys'
import { SHOW_FILTERS } from '../pageroom'
import { number, visible } from '../text'
import KeyHint from './KeyHint.vue'

export interface Choice {
  value: string
  label: string
  count?: number
  /** Whether it is so many or more. */
  atLeast?: boolean
}
const props = defineProps<{ name: string; act: Act; choices: Choice[]; chips?: boolean; named?: boolean }>()
const chosen = defineModel<string>({ required: true })

const group = useId()
const box = useTemplateRef('box')
const show = inject(SHOW_FILTERS, null)
useKey(
  () => props.act,
  async () => {
    await show?.()
    ;(box.value?.querySelector<HTMLInputElement>('input:checked') ?? box.value?.querySelector('input'))?.focus()
  },
  { does: () => `To ${props.name.toLowerCase()}` },
)
</script>

<template>
  <div ref="box" class="choices" :class="{ chips, named }" role="radiogroup" :aria-label="name">
    <div class="choices-name"><span v-if="!chips || named">{{ name }}</span><KeyHint :act="act" /></div>
    <label v-for="choice in choices" :key="choice.value" class="choice">
      <input v-model="chosen" type="radio" :name="group" :value="choice.value">
      <span class="choice-label">{{ visible(choice.label) }}</span>
      <span v-if="choice.count !== undefined" class="count">{{ number(choice.count) }}{{ choice.atLeast ? '+' : '' }}</span>
    </label>
  </div>
</template>
