<script setup lang="ts">
// What an operation does to what is there, where there is no room for its pill: what asks twice says so,
// what changes things has a pen, and what keeps your data as it is has nothing.
import { computed } from 'vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { visible } from '../../text'
import { type Does, safetyOf } from '../search/form'

const props = defineProps<{ of: Does }>()
const safety = computed(() => safetyOf(props.of))
</script>

<template>
  <span v-if="safety.mark === 'twice'" class="safety twice small">{{ visible(safety.said) }}</span>
  <span v-else-if="safety.mark" class="safety" :title="visible(safety.said)"><ShapeIcon shape="pen" class="changing" /><span class="hidden">{{ visible(safety.said) }}</span></span>
</template>
