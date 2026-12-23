<script setup lang="ts">
// What a scope takes: on its way, its bytes, or why they can't be told.
import { computed } from 'vue'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { ago } from '../../time'
import type { Sized } from './shapes'

const props = defineProps<{ size: Sized }>()
const tip = computed(() => {
  const { size_problem: problem, sized_at: at } = props.size
  return [`Counted ${ago(at)}`, ...(problem ? [visible([problem.message, problem.hint].filter(Boolean).join('. '))] : [])].join('. ')
})
</script>

<template>
  <span v-if="!size.sized_at" class="muted">counting…</span>
  <span v-else :title="tip">
    <template v-if="size.bytes !== null">{{ humanSize(size.bytes) }}</template>
    <span v-if="size.size_problem" class="pill is-partial">{{ size.bytes === null ? 'not counted' : 'not all of it' }}<span class="hidden">: {{ visible(size.size_problem.message) }}</span></span>
  </span>
</template>
