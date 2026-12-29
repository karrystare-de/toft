<script setup lang="ts" generic="Row">
// The first rows of a list of the week, and the others when they are asked for. What the server left
// out of it is said by the slot `cut`, with how many that is.
import { computed, ref } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { number } from '../../text'
import { useKept } from '../../visits'

const props = defineProps<{ rows: readonly Row[]; name: string; total?: number }>()
const FIRST = 10
const all = ref(false)
useKept(`the week: all of ${props.name}`, all)
const shown = computed(() => (all.value ? props.rows : props.rows.slice(0, FIRST)))
const cut = computed(() => (props.total ?? 0) - props.rows.length)
</script>

<template>
  <slot v-for="row in shown" :row="row" />
  <div v-if="rows.length > FIRST" :data-rest="all ? undefined : ''"><KeyButton alike small @press="all = !all">{{ all ? 'Show fewer' : `Show ${number(rows.length - FIRST)} more` }}</KeyButton></div>
  <p v-if="cut > 0" class="small" :data-rest="rows.length > FIRST && !all ? undefined : ''"><slot name="cut" :many="number(cut)" /></p>
</template>
