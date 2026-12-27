<script setup lang="ts">
// The hours of a month that went into meetings and into time blocks, level by level, up to now.
import { computed } from 'vue'
import { monthDay, monthsOf, plus } from '../../days'
import SharesCard, { type Share } from './SharesCard.vue'
import type { Numbers } from './shapes'
import { dayOf, hoursIn } from './trends'

const props = defineProps<{
  numbers: Numbers
  /** The first day of the month. */
  month: string
  hatched: string
}>()
const today = computed(() => dayOf(props.numbers.at))
/** `1 to 22 Dec`; the whole month of one that is over. */
const days = computed(() => {
  const last = plus(`${props.month.slice(0, 7)}-28`, 4).slice(0, 7)
  const end = today.value.slice(0, 7) === props.month.slice(0, 7) ? today.value : plus(`${last}-01`, -1)
  return `1 to ${monthDay(end, today.value)}`
})
const lines = computed(() => props.numbers.levels.map(({ name, archived_at: archived }) => {
  const line = props.numbers.trends.find((one) => one.level === name && one.by === 'month' && one.begins === props.month)
  const [meetings, blocks] = [line?.meeting_seconds ?? null, line?.block_seconds ?? null]
  return { name, line, meetings, blocks, archived }
}))
const total = computed(() => lines.value.reduce((sum, { meetings, blocks }) => sum + (meetings ?? 0) + (blocks ?? 0), 0))
const isWhole = computed(() => lines.value.every(({ line, meetings, blocks }) => !line || (meetings !== null && blocks !== null)))
const rows = computed(() => lines.value.map(({ name, line, meetings, blocks, archived }): Share => {
  const month = monthsOf([props.month])
  if (!line) return { name, parts: [0, 0], said: 'none', under: archived && dayOf(archived) < props.month ? `archived ${monthDay(dayOf(archived), today.value)}` : `not made yet in ${month}` }
  if (meetings === null || blocks === null) return { name, parts: [0, 0], said: 'not known', under: 'it can’t be read now' }
  const all = meetings + blocks
  if (!all) return { name, parts: [0, 0], said: 'none', under: 'nothing booked' }
  const share = isWhole.value ? ` · ${Math.round((100 * all) / total.value)} %` : ''
  return { name, parts: [meetings, blocks], said: hoursIn(all), under: `${hoursIn(meetings)} in meetings, ${hoursIn(blocks)} in time blocks${share}` }
}))
</script>

<template>
  <SharesCard
    class="every-hours" data-rows="hours" name="Hours of each level" :total="`${isWhole ? '' : 'at least '}${hoursIn(total)}`" :what="`in meetings and time blocks, ${days}`"
    :legend="['meetings', 'time blocks']" column="Hours in meetings and time blocks" :rows="rows" :hatched="hatched"
  />
</template>
