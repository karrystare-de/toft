<script setup lang="ts">
// One day over all levels, as a list: what of Personal's is on, by its title, and when each tenant's
// owner is busy; what each overlaps with; and the hours that are left.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import EmptyState from '../../components/EmptyState.vue'
import { monday, weekday, WEEKDAYS } from '../../days'
import { pageIn, withQuery } from '../../levels'
import { openIn } from '../artifacts/address'
import { keyOf, noTime } from '../schedule/schedule'
import type { Entry } from '../schedule/shapes'
import LevelName from './LevelName.vue'
import type { MyFree } from './shapes'
import { freeOn, isMine, onDay, type Overlap, takesTime, whatOf, whenOf, withIt } from './week'

const props = defineProps<{
  day: string; entries: Entry[]; overlaps: Overlap[]; today: string
  /** What Personal has free; null while it is not known. */
  free: MyFree | null
}>()
const rows = computed(() => onDay(props.entries, props.day))
const left = computed(() => (props.free ? freeOn(props.day, props.free.free, props.entries) : []))
const isWorked = (day: string, { days }: MyFree) => days.includes(WEEKDAYS[weekday(day)] ?? '')
/** Of a day that is not over, and one its reader works on. */
const saysFree = computed(() => !!props.free && props.day >= props.today && isWorked(props.day, props.free))
/** To the entry itself; of a tenant's, to its schedule that week: which one it is, nobody here knows. */
const toOf = (one: Entry) => (isMine(one)
  ? withQuery(openIn(one.level, { id: one.id, type: 'schedule_entry' }), { on: one.on })
  : withQuery(pageIn(one.level, 'schedule'), { when: monday(props.day) }))
</script>

<template>
  <EmptyState v-if="!rows.length" title="Nothing on this day in any level" />
  <div v-else class="scroll">
    <table class="every-list" aria-label="What is on">
      <thead><tr><th scope="col">When</th><th scope="col">Length</th><th scope="col">Level</th><th scope="col">What</th><th scope="col">Overlaps with</th></tr></thead>
      <tbody>
        <tr v-for="one in rows" :key="keyOf(one)">
          <td>{{ whenOf(one, day, today) }}</td>
          <td>{{ one.length ?? '–' }}</td>
          <td><LevelName :of="one.level" plain /></td>
          <td><RouterLink class="plain" :to="toOf(one)">{{ whatOf(one) }}<span v-if="!isMine(one)" class="hidden">: to its schedule</span></RouterLink><span v-if="noTime(one)" class="muted">, {{ noTime(one) }}</span></td>
          <td>{{ withIt(one, overlaps) || (takesTime(one) ? 'nothing' : '–') }}</td>
        </tr>
      </tbody>
    </table>
  </div>
  <p v-if="saysFree && free" class="small">{{ left.length ? `Free between ${free.hours.replace('-', ' and ')}: ${left.join(', ')}.` : `No half hour is free between ${free.hours.replace('-', ' and ')}.` }}</p>
</template>
