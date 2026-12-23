<script setup lang="ts">
// One of several, as radio buttons: the arrows move between them, and its key goes to it.
import { useId, useTemplateRef } from 'vue'
import { useKey } from '../keys'
import { visible } from '../text'
import KeyHint from './KeyHint.vue'

export interface Choice {
  value: string
  label: string
  count?: number
}
const props = defineProps<{ name: string; keys: string; choices: Choice[]; chips?: boolean; named?: boolean }>()
const chosen = defineModel<string>({ required: true })

const group = useId()
const box = useTemplateRef('box')
useKey(
  () => props.keys,
  () => (box.value?.querySelector<HTMLInputElement>('input:checked') ?? box.value?.querySelector('input'))?.focus(),
)
</script>

<template>
  <div ref="box" class="choices" :class="{ chips, named }" role="radiogroup" :aria-label="name">
    <div class="choices-name"><span v-if="!chips || named">{{ name }}</span><KeyHint :keys="keys" /></div>
    <label v-for="choice in choices" :key="choice.value" class="choice">
      <input v-model="chosen" type="radio" :name="group" :value="choice.value">
      <span class="choice-label">{{ visible(choice.label) }}</span>
      <span v-if="choice.count !== undefined" class="count">{{ choice.count }}</span>
    </label>
  </div>
</template>
