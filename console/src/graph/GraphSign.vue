<script setup lang="ts">
// What an artifact of a kind, or a link of a type, looks like in a graph, beside its name in words.
import { computed } from 'vue'
import { colourOf, lineOf } from './look'

const props = defineProps<{ kind?: string; round?: boolean; link?: string }>()
const DASHES = { solid: undefined, dashed: '5 3', dotted: '1.5 3' }
const fill = computed(() => `var(${colourOf(props.kind ?? '')})`)
const line = computed(() => (props.link === undefined ? null : lineOf(props.link)))
</script>

<template>
  <svg v-if="line" class="graph-sign" viewBox="0 0 22 10" width="22" height="10" aria-hidden="true">
    <path d="M1 5h20" fill="none" stroke-width="2" :style="{ stroke: `var(${line.colour})` }" :stroke-dasharray="DASHES[line.line]" />
  </svg>
  <svg v-else class="graph-sign" viewBox="0 0 10 10" width="10" height="10" aria-hidden="true">
    <circle v-if="round" cx="5" cy="5" r="5" :style="{ fill }" />
    <rect v-else width="10" height="10" rx="2" :style="{ fill }" />
  </svg>
</template>
