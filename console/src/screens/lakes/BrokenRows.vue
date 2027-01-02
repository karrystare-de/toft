<script setup lang="ts">
// Some of the rows that break a rule, under a heading for each rule. Only the page that asked for them
// has them; what tells of the broken rule there has a link here (`go`).
import { useTemplateRef } from 'vue'
import type { Broken } from '../../brokenrows'
import { number, visible } from '../../text'
import SampleRows from '../pipelines/SampleRows.vue'

defineProps<{
  level: string
  rules: readonly Broken[]
  columns?: { name: string; type: string }[]
  /** Each is a card of its own on the page, and no part of one. */
  cards?: boolean
}>()
const first = useTemplateRef<HTMLElement[]>('heading')
const called = ({ place, step }: Broken) => `Rows that break rule ${place}${step ? ` of step ${visible(step)}` : ''}`
const counted = ({ violations, sample: { rows } }: Broken) =>
  (violations !== null && violations > rows.length ? `the first ${number(rows.length)} of ${number(violations)}` : number(rows.length))
defineExpose({
  go: () => {
    const to = first.value?.[0]
    to?.scrollIntoView?.({ block: 'start' })
    to?.focus({ preventScroll: true })
  },
})
</script>

<template>
  <section v-for="one in rules" :key="`${one.step} ${one.place}`" :class="cards ? 'card' : 'stack'" :aria-label="called(one)">
    <component :is="cards ? 'h2' : 'h3'" ref="heading" class="broken-rule" tabindex="-1">{{ called(one) }} <span class="count">{{ counted(one) }}</span></component>
    <SampleRows :level="level" :label="called(one)" :rows="one.sample" :columns="columns" />
    <slot />
  </section>
</template>
