<script setup lang="ts">
// One field of a profile's form: its name, what it takes, and what is wrong with it. The field
// itself is in the slot, which is given its id and what describes it.
import { useId } from 'vue'
import SaidWords from '../../components/SaidWords.vue'
import { visible } from '../../text'
import type { Wrong } from './typed'

defineProps<{ name: string; kind?: string; required?: boolean; wide?: boolean; help?: string; wrong?: Wrong | null }>()
defineSlots<{ default: (field: { id: string; described: string; invalid: boolean }) => unknown }>()
const id = useId()
</script>

<template>
  <div class="param vault-field" :class="{ wrong, 'is-wide': wide }">
    <div class="param-name">
      <label :for="id"><b class="mono">{{ visible(name) }}</b></label>
      <span v-if="required" class="pill is-partial">required</span>
      <span v-if="kind" class="muted small">{{ kind }}</span>
    </div>
    <div class="param-value">
      <slot :id="id" :described="wrong ? `${id}-wrong ${id}-help` : `${id}-help`" :invalid="!!wrong" />
      <div v-if="wrong" :id="`${id}-wrong`" class="problem" role="alert"><SaidWords :text="wrong.message" />. <span class="vault-fix"><b>How to fix:</b> <SaidWords :text="wrong.hint" /></span></div>
      <div :id="`${id}-help`" class="muted small">{{ visible((help ?? '').replaceAll('`', '')) }}</div>
    </div>
  </div>
</template>
