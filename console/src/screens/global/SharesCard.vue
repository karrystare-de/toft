<script setup lang="ts">
// What each level has of something, as a bar of two parts, on one scale for all levels.
import { computed } from 'vue'
import LevelName from './LevelName.vue'

export interface Share {
  name: string
  /** The two parts of its bar, in any unit. */
  parts: [solid: number, hatched: number]
  /** What it has besides, of which nobody knows the part. */
  unsaid?: number
  /** What is said beside the bar, and under it. */
  said: string
  under: string
}
const props = defineProps<{
  name: string
  total: string
  what: string
  /** What the two parts of a bar are. */
  legend: [solid: string, hatched: string]
  /** What the bars show, over their column. */
  column: string
  rows: Share[]
  hatched: string
}>()
const most = computed(() => Math.max(...props.rows.map(({ parts: [solid, rest], unsaid = 0 }) => solid + rest + unsaid)))
const width = (n: number) => `${most.value ? (100 * n) / most.value : 0}%`
</script>

<template>
  <section class="card every-shares" :aria-label="name">
    <div class="row"><b class="total">{{ total }}</b> <span class="muted">{{ what }}</span></div>
    <div class="every-legend">
      <span><svg viewBox="0 0 10 10" aria-hidden="true"><rect width="10" height="10" rx="2" class="every-solid" /></svg>{{ legend[0] }}</span>
      <span><svg viewBox="0 0 10 10" aria-hidden="true"><rect width="10" height="10" rx="2" :fill="hatched" /></svg>{{ legend[1] }}</span>
    </div>
    <table :aria-label="name">
      <thead class="hidden"><tr><th scope="col">Level</th><th scope="col">{{ column }}</th></tr></thead>
      <tbody>
        <tr v-for="{ name: level, parts: [solid, rest], unsaid, said, under } in rows" :key="level" :data-row="level">
          <th scope="row"><LevelName :of="level" /></th>
          <td>
            <span class="every-share">
              <svg aria-hidden="true">
                <rect v-if="solid" :width="width(solid)" height="14" class="every-solid" />
                <rect v-if="rest" :x="width(solid)" :width="width(rest)" height="14" :fill="hatched" />
                <rect v-if="unsaid" :width="width(unsaid)" height="14" class="every-ground" />
              </svg>
              <b>{{ said }}</b>
            </span>{{ ' ' }}
            <span class="muted small">{{ under }}</span>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
