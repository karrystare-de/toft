<script setup lang="ts">
// Screen 34: every level side by side, in counts, sizes, days and lengths of time alone, and one week
// over them all. Nothing on it names what is in a tenant, and nothing on it changes a level. What it
// shows is in its address.
import { computed, useId } from 'vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import { useFilters } from '../../filters'
import { GLOBAL } from '../../screens'
import { midnight } from '../../time'
import FactsTable from './FactsTable.vue'
import EveryWeek from './EveryWeek.vue'
import HoursCard from './HoursCard.vue'
import { useNumbers } from './numbers'
import StorageCard from './StorageCard.vue'
import { MEASURES, monthsIn } from './trends'
import TrendsTable from './TrendsTable.vue'

const { numbers, failure } = useNumbers((told) => told && told.levels.map(({ name }) => name))
const { filters, pick } = useFilters(['show', 'by', 'month', 'week', 'day'])

/** What is picked: the first of `of` when the address says none that there is, or `usual`. */
const picked = (name: 'show' | 'by' | 'month', of: () => { value: string }[], usual = () => of()[0]?.value ?? '') =>
  computed({
    get: () => of().find(({ value }) => value === filters.value[name])?.value ?? usual(),
    set: (value) => void pick({ [name]: value === usual() ? '' : value }),
  })
const BY = [{ value: 'day', label: 'By day' }, { value: 'week', label: 'By week' }]
const months = computed(() => monthsIn(numbers.value?.trends ?? []))
const show = picked('show', () => [...MEASURES])
const by = picked('by', () => BY, () => 'week')
const month = picked('month', () => months.value, () => months.value.at(-1)?.value ?? `${midnight().slice(0, 7)}-01`)
const measure = computed(() => MEASURES.filter(({ value }) => value === show.value))

const hatch = useId()
const hatched = `url(#${hatch})`
</script>

<template>
  <section class="page">
    <svg class="every-hatch" width="0" height="0" aria-hidden="true">
      <pattern :id="hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="5" height="5" class="every-ground" /><rect width="2" height="5" class="every-line" /></pattern>
    </svg>
    <div class="row">
      <div class="grow">
        <h1>{{ GLOBAL.label }}</h1>
        <div class="muted">Where your storage and your work went, level by level, in counts, sizes and times. What is inside a tenant never shows here.</div>
      </div>
      <ChoiceRow v-if="months.length > 1" v-model="month" name="Month" act="when" chips :choices="months" />
    </div>
    <template v-if="numbers">
      <div class="cards">
        <StorageCard :numbers="numbers" :month="month" :hatched="hatched" />
        <HoursCard :numbers="numbers" :month="month" :hatched="hatched" />
      </div>
    </template>
    <p v-else class="muted">{{ failure ? 'The levels can’t be shown now.' : 'Asking every level…' }}</p>
    <EveryWeek :week="filters.week" :day="filters.day" @go="pick" />
    <template v-if="numbers">
      <FactsTable :numbers="numbers" />
      <section class="group" aria-labelledby="every-trends">
        <div class="row">
          <h2 id="every-trends" class="grow">Trends</h2>
          <ChoiceRow v-model="show" name="What is counted" act="kind" chips :choices="[...MEASURES]" />
          <ChoiceRow v-model="by" name="Days or weeks" act="type" chips :choices="BY" />
        </div>
        <TrendsTable v-for="one in measure" :key="one.value" :numbers="numbers" :measure="one" :by="by === 'day' ? 'day' : 'week'" :hatched="hatched" />
      </section>
    </template>
  </section>
</template>
