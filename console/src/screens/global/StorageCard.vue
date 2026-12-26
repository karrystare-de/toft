<script setup lang="ts">
// What the files of every level take now, on one scale, and how much the lakes of each grew in a month.
import { computed } from 'vue'
import { monthsOf } from '../../days'
import { humanSize } from '../../size'
import { heldBy, isUnread } from './numbers'
import type { Held, Numbers } from './shapes'
import SharesCard, { type Share } from './SharesCard.vue'
import { sizeOf } from './words'

const props = defineProps<{
  numbers: Numbers
  /** The first day of the month. */
  month: string
  hatched: string
}>()

const rows = computed(() => props.numbers.levels.map((one): Share => {
  const lakes = Math.min(one.lake_bytes ?? 0, one.bytes ?? 0)
  return { name: one.name, parts: [lakes, (one.bytes ?? 0) - lakes], ...saidOf(one) }
}))
const all = computed(() => {
  const { levels } = props.numbers
  const some = levels.filter(({ bytes }) => typeof bytes === 'number')
  const total = humanSize(some.reduce((sum, { bytes }) => sum + (bytes ?? 0), 0))
  if (levels.some(({ bytes }) => bytes === undefined)) return { total, what: 'used now, as far as it is counted' }
  const whole = some.length === levels.length && !levels.some(({ unread_folders: left }) => left)
  return { total: whole ? total : `at least ${total}`, what: 'used now by all levels' }
})

function saidOf(one: Held): Pick<Share, 'said' | 'under'> {
  if (one.bytes === undefined) return { said: '…', under: 'being counted' }
  if (one.bytes === null) return { said: 'not known', under: 'it can’t be read now' }
  if (!one.bytes && !one.unread_folders) return { said: 'none', under: 'nothing stored' }
  return { said: sizeOf(one), under: [lakesOf(one), grewOf(one.name)].filter(Boolean).join(', ') }
}
function lakesOf(one: Held): string {
  if (typeof one.lake_bytes !== 'number') return ''
  return one.lake_bytes ? `lakes ${humanSize(one.lake_bytes)}` : 'no lakes'
}
/** `512.0 MiB more in December`; '' of a level that has no lakes, or was not there then. */
function grewOf(level: string): string {
  const grew = props.numbers.trends.find((one) => one.level === level && one.by === 'month' && one.begins === props.month)?.lake_growth
  if (typeof grew !== 'number' || !heldBy(props.numbers, level)?.lake_bytes || isUnread(props.numbers.unread, level, 'dataset')) return ''
  const month = monthsOf([props.month])
  return grew ? `${humanSize(Math.abs(grew))} ${grew > 0 ? 'more' : 'less'} in ${month}` : `no growth in ${month}`
}
</script>

<template>
  <SharesCard
    class="every-storage" name="Storage used by each level" :total="all.total" :what="all.what" :legend="['lakes', 'everything else']"
    column="What its files take" :rows="rows" :hatched="hatched"
  />
</template>
