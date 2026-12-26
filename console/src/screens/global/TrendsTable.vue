<script setup lang="ts">
// What was done in each level, by day or by week: a row of bars, on one scale for all levels, over the
// numbers that they are drawn from.
import { computed } from 'vue'
import LevelName from './LevelName.vue'
import type { Numbers } from './shapes'
import { drawn, type Measure, PLACE } from './trends'

const props = defineProps<{ numbers: Numbers; measure: Measure; by: 'day' | 'week'; hatched: string }>()
const picture = computed(() => drawn(props.numbers, props.measure, props.by))
/** A part that is hatched has the pattern for its colour; the others have one of the styles'. */
const fillOf = (look: string) => (look === 'hatched' ? { fill: props.hatched } : { class: `every-${look}` })
</script>

<template>
  <div class="card every-card">
    <div class="every-legend">
      <span v-for="[look, name] in measure.legend" :key="name"><svg viewBox="0 0 10 10" aria-hidden="true"><rect width="10" height="10" rx="2" v-bind="fillOf(look)" /></svg>{{ name }}</span>
      <span class="muted">{{ picture.scale }}</span>
    </div>
    <div class="scroll">
      <table class="every-trends">
        <caption class="hidden">{{ measure.label }} by {{ by }} in each level</caption>
        <thead>
          <tr>
            <th scope="col"><span class="hidden">Level</span></th>
            <th v-for="head in picture.heads" :key="head.begins" scope="col" :class="{ 'is-off': head.weekend }" :title="head.title"><b>{{ head.head }}</b><br>{{ head.under }}</th>
            <th scope="col">in all</th>
          </tr>
        </thead>
        <tbody v-for="one in picture.levels" :key="one.level">
          <tr v-if="one.none"><th scope="rowgroup"><LevelName :of="one.level" plain /></th><td :colspan="picture.heads.length + 1" class="every-none">{{ one.none }}</td></tr>
          <template v-else>
            <tr class="every-bars">
              <th scope="rowgroup"><LevelName :of="one.level" plain /><span v-if="one.gone" class="muted small">{{ one.gone }}</span></th>
              <td v-for="(bar, at) in one.bars" :key="at" :class="{ 'is-off': bar.weekend }" :title="bar.title">
                <svg :viewBox="`0 0 ${PLACE.width} ${PLACE.height}`" aria-hidden="true"><rect v-for="part in bar.parts" :key="part.look" :y="part.y" :height="part.height" :width="PLACE.width" rx="2" v-bind="fillOf(part.look)" /></svg>
              </td>
              <td />
            </tr>
            <tr v-for="row in one.rows" :key="row.name">
              <th scope="row">{{ row.name }}</th>
              <td v-for="(cell, at) in row.cells" :key="at" :class="{ 'is-off': cell.weekend, 'is-bad': cell.bad }">{{ cell.said }}</td>
              <td>{{ row.all }}</td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
  <p class="muted small">{{ picture.notes }} Each level counts its own; Global asks when you open it and keeps nothing. Opening it records no run.</p>
</template>
