<script setup lang="ts">
// What the files of every level take now, on one scale, and how much the lakes of each grew in a month.
import { computed } from 'vue'
import { monthsOf } from '../../days'
import { humanSize } from '../../size'
import { heldBy, isUnread } from './numbers'
import LevelName from './LevelName.vue'
import type { Held, Numbers } from './shapes'
import { sizeOf } from './words'

const props = defineProps<{
  numbers: Numbers
  /** The first day of the month. */
  month: string
  hatched: string
}>()

const most = computed(() => Math.max(...props.numbers.levels.map(({ bytes }) => bytes ?? 0)))
const rows = computed(() => props.numbers.levels.map((one) => {
  const lakes = Math.min(one.lake_bytes ?? 0, one.bytes ?? 0)
  const share = (bytes: number) => (most.value ? (100 * bytes) / most.value : 0)
  return { name: one.name, lakes: share(lakes), rest: share((one.bytes ?? 0) - lakes), ...saidOf(one) }
}))
const all = computed(() => {
  const { levels } = props.numbers
  const some = levels.filter(({ bytes }) => typeof bytes === 'number')
  const total = humanSize(some.reduce((sum, { bytes }) => sum + (bytes ?? 0), 0))
  if (levels.some(({ bytes }) => bytes === undefined)) return { total, what: 'used now, as far as it is counted' }
  const whole = some.length === levels.length && !levels.some(({ unread_folders: left }) => left)
  return { total: whole ? total : `at least ${total}`, what: 'used now by all levels' }
})

function saidOf(one: Held): { total: string; under: string } {
  if (one.bytes === undefined) return { total: '…', under: 'being counted' }
  if (one.bytes === null) return { total: 'not known', under: 'it can’t be read now' }
  if (!one.bytes && !one.unread_folders) return { total: 'none', under: 'nothing stored' }
  return { total: sizeOf(one), under: [lakesOf(one), grewOf(one.name)].filter(Boolean).join(', ') }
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
  <section class="card every-storage" aria-label="Storage used by each level">
    <div class="row"><b class="total">{{ all.total }}</b> <span class="muted">{{ all.what }}</span></div>
    <div class="every-legend">
      <span><svg viewBox="0 0 10 10" aria-hidden="true"><rect width="10" height="10" rx="2" class="every-solid" /></svg>lakes</span>
      <span><svg viewBox="0 0 10 10" aria-hidden="true"><rect width="10" height="10" rx="2" :fill="hatched" /></svg>everything else</span>
    </div>
    <table>
      <thead class="hidden"><tr><th scope="col">Level</th><th scope="col">What its files take</th></tr></thead>
      <tbody>
        <tr v-for="row in rows" :key="row.name" :data-row="row.name">
          <th scope="row"><LevelName :of="row.name" /></th>
          <td>
            <span class="every-share">
              <svg aria-hidden="true">
                <rect v-if="row.lakes" :width="`${row.lakes}%`" height="14" class="every-solid" />
                <rect v-if="row.rest" :x="`${row.lakes}%`" :width="`${row.rest}%`" height="14" :fill="hatched" />
              </svg>
              <b>{{ row.total }}</b>
            </span>{{ ' ' }}
            <span class="muted small">{{ row.under }}</span>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
