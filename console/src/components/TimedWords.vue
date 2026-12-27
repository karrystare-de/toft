<script setup lang="ts">
// Words with moments in them that were put there by `timed`: each shows as everywhere else (`TimeOf`),
// with its seconds where they are `exact`.
import { computed } from 'vue'
import { momentsIn } from '../time'
import TimeOf from './TimeOf.vue'

const props = defineProps<{ text: string; exact?: boolean }>()
const parts = computed(() => momentsIn(props.text))
</script>

<template>
  <template v-for="(part, at) in parts" :key="at"><TimeOf v-if="at % 2" :at="part" :exact="exact" /><template v-else>{{ part }}</template></template>
</template>
