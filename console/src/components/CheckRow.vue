<script setup lang="ts">
// Several of a list, as check boxes: none ticked is all of them. Its key goes to the first.
import { useTemplateRef } from 'vue'
import { useKey } from '../keys'
import { visible } from '../text'
import type { Choice } from './ChoiceRow.vue'
import KeyHint from './KeyHint.vue'

const props = defineProps<{ name: string; keys: string; choices: Choice[] }>()
/** Those that are ticked. */
const chosen = defineModel<string[]>({ required: true })
defineSlots<{ default?: (one: { choice: Choice }) => unknown }>()

const box = useTemplateRef('box')
useKey(() => props.keys, () => box.value?.querySelector('input')?.focus())
const toggle = (value: string) => {
  chosen.value = chosen.value.includes(value) ? chosen.value.filter((one) => one !== value) : [...chosen.value, value]
}
</script>

<template>
  <div ref="box" class="choices" role="group" :aria-label="name">
    <div class="choices-name"><span>{{ name }}</span><KeyHint :keys="keys" /></div>
    <label v-for="choice in choices" :key="choice.value" class="choice ticked">
      <input type="checkbox" :checked="chosen.includes(choice.value)" @change="toggle(choice.value)">
      <slot :choice="choice" />
      <span class="choice-label grow">{{ visible(choice.label) }}</span>
      <span v-if="choice.count !== undefined" class="count">{{ choice.count }}</span>
    </label>
  </div>
</template>
