<script setup lang="ts">
// A week by its hours, all levels in one: Personal's entries by their titles, a tenant's by its name,
// each with its level's colour at its edge.
// It is looked at, and nothing in it is moved. A press on anything of a day shows that day as a list,
// and so does the day's name, which the keys reach.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { plus, shortDay, weekday, WEEKDAYS } from '../../days'
import { levelNamed } from '../../levels'
import { toneOf } from '../../tones'
import { barsOf, hoursShown, keyOf, noTime, type Part, partsOf, timeOf, weekOf } from '../schedule/schedule'
import type { Entry } from '../schedule/shapes'
import { isMine, nameOf, tipOf, whatOf } from './week'

const props = defineProps<{ /** Its Monday. */ from: string; entries: Entry[]; today: string; /** In minutes. */ now: number }>()
const emit = defineEmits<{ day: [day: string] }>()
const HOUR = 48 // px
const BAR = 24 // px, of a line of whole days

const days = computed(() => weekOf(props.from))
const parts = computed(() => days.value.map((day) => partsOf(props.entries, day)))
const hours = computed(() => hoursShown(parts.value.flat()))
const bars = computed(() => barsOf(props.entries.filter((one) => one.all_day), props.from))
const lines = computed(() => Math.max(0, ...bars.value.map((bar) => bar.row + 1)))
const top = (minutes: number) => ((minutes - hours.value[0] * 60) / 60) * HOUR
const styleOf = (part: Part) => ({
  top: `${top(part.from)}px`, height: `${((part.to - part.from) / 60) * HOUR - 1}px`,
  left: `calc(${(part.column * 100) / part.columns}% + 2px)`, width: `calc(${100 / part.columns}% - 4px)`,
})
const looksOf = (one: Entry) => [toneOf(levelNamed(one.level)), { 'is-mine': isMine(one), 'is-free': noTime(one) }]
const headOf = (one: Entry) => (isMine(one) ? whatOf(one) : nameOf(one.level))
</script>

<template>
  <div class="card every-week" role="group" aria-label="The week by its hours">
    <div class="every-wide">
      <div class="every-days every-heads">
        <span />
        <div v-for="day in days" :key="day" class="every-head" :data-day="day" :class="{ 'is-today': day === today, 'is-off': weekday(day) > 4 }">
          <KeyButton alike small look="head" :label="`${WEEKDAYS[weekday(day)]} ${Number(day.slice(8))}, as a list`" @press="emit('day', day)"><b>{{ WEEKDAYS[weekday(day)] }}</b> {{ Number(day.slice(8)) }}</KeyButton>
        </div>
      </div>
      <div v-if="bars.length" class="every-days every-whole" :style="{ height: `${lines * BAR + 6}px` }">
        <span class="muted small">all day</span>
        <div
          v-for="bar in bars" :key="keyOf(bar.one)" class="every-busy" :class="looksOf(bar.one)" :title="tipOf(bar.one, today)"
          :style="{ gridColumn: `${bar.first + 2} / ${bar.last + 3}`, marginTop: `${bar.row * BAR + 3}px` }" @click="emit('day', plus(from, bar.first))"
        ><span class="hidden">{{ tipOf(bar.one, today) }}</span><span aria-hidden="true">{{ bar.more ? '‹ ' : '' }}<b>{{ headOf(bar.one) }}</b>{{ isMine(bar.one) ? '' : ' · busy' }}{{ bar.goesOn ? ' ›' : '' }}</span></div>
      </div>
      <div class="every-days every-hours-of" :style="{ height: `${(hours[1] - hours[0]) * HOUR}px` }">
        <div class="every-clock" aria-hidden="true"><span v-for="hour in hours[1] - hours[0] - 1" :key="hour" class="small muted" :style="{ top: `${hour * HOUR - 8}px` }">{{ timeOf((hours[0] + hour) * 60) }}</span></div>
        <div v-for="(day, at) in days" :key="day" class="every-day" :class="{ 'is-today': day === today, 'is-off': weekday(day) > 4 }" role="group" :aria-label="shortDay(day, today)">
          <div
            v-for="part in parts[at]" :key="keyOf(part.one)" class="every-busy" :class="[looksOf(part.one), { 'is-low': part.to - part.from < 40 }]"
            :title="tipOf(part.one, today)" :style="styleOf(part)" @click="emit('day', day)"
          ><span class="hidden">{{ tipOf(part.one, today) }}</span><span aria-hidden="true">{{ part.more ? '… ' : '' }}<b>{{ headOf(part.one) }}</b>{{ part.one.length ? ` · ${part.one.length}` : '' }}</span></div>
          <span v-if="day === today && now >= hours[0] * 60 && now <= hours[1] * 60" class="every-now" :title="`now, ${timeOf(now)}`" :style="{ top: `${top(now)}px` }" />
        </div>
      </div>
    </div>
  </div>
</template>
