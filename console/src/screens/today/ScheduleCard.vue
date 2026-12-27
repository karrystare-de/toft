<script setup lang="ts">
// What the schedule has today, by the hour: what is over, what is on now and what comes next, each with
// a way to join it.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { useKey } from '../../keys'
import { notActive, pageIn, withQuery } from '../../levels'
import { inRow } from '../../rows'
import { visible } from '../../text'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import { joinAt, sentence } from '../schedule/changes'
import { keyOf, NAMES, noTime } from '../schedule/schedule'
import { isPersonals, many, titleOf } from '../tasks/tasks'
import PartCard from './PartCard.vue'
import type { Part } from './parts'
import type { Scheduled } from './shapes'

const props = defineProps<{ level: string; part: Part<'schedule'> }>()
const FIRST = 8 // rows, until the reader asks for the others

const all = ref(false)
useKept('the day: all entries', all)
const entries = computed(() => props.part.is?.entries ?? [])
/** Without those that are over, the earliest first, when there is no room for all: what is still to come shows. */
const shown = computed(() => {
  if (all.value) return entries.value
  let left = entries.value.length - FIRST
  return entries.value.filter((one) => one.state !== 'over' || left-- <= 0).slice(0, FIRST)
})
/** What stands after the line that says what time it is: the first that begins later. */
const later = computed(() => shown.value.find((one) => one.at !== null && !['over', 'on now'].includes(one.state ?? '')))
const time = computed(() => props.part.is?.now.slice(11, 16))
const about = (one: Scheduled) => [
  one.kind !== 'meeting' && NAMES[one.kind], (one.at !== null || one.last_day !== one.day) && one.length, noTime(one), one.repeats, one.clock && `${one.clock_at} in ${visible(one.clock)}`,
].filter(Boolean).join(' · ')

const joins = inRow('join')
useKey(() => 'join', joins.press, { ...joins, spare: true }) // in a row of the running jobs it is that one's
</script>

<template>
  <PartCard :part="part" title="Schedule" :count="entries.length ? many(entries.length, 'entry', 'entries') : ''" rows="schedule">
    <template v-for="one in shown" :key="keyOf(one)">
      <div v-if="one === later" class="day-now small"><span>{{ time }}</span><hr><span>now</span></div>
      <div class="day-row" :class="{ 'is-over': one.state === 'over' }" :data-row="keyOf(one)">
        <span class="day-when small">{{ one.when.replace('-', '–') }}</span>
        <div class="grow">
          <RouterLink class="plain strong" :to="withQuery(openIn(level, { id: one.id, type: 'schedule_entry' }), { on: one.on })">{{ titleOf(one) }}</RouterLink>
          <template v-if="isPersonals(one)">{{ ' ' }}<LevelDot personal read-only /></template>
          <template v-if="one.state">{{ ' ' }}<span class="pill" :class="{ 'is-on': one.state === 'on now' }">{{ one.state }}</span></template>
          <div v-if="about(one)" class="muted small">{{ about(one) }}</div>
          <p v-for="note in one.notes" :key="note" class="small">{{ sentence(visible(note)) }}</p>
        </div>
        <KeyButton v-if="one.join" in-row="join" small :label="`Join “${titleOf(one)}”: ${visible(one.join)}`" @press="joinAt(one.join)">Join</KeyButton>
      </div>
    </template>
    <div v-if="shown.length && !later" class="day-now small"><span>{{ time }}</span><hr><span>now</span></div>
    <div v-if="entries.length > FIRST" :data-rest="all ? undefined : ''"><KeyButton alike small @press="all = !all">{{ all ? 'Show fewer' : `Show ${entries.length - FIRST} more` }}</KeyButton></div>
    <p v-if="!entries.length && part.whole" class="muted">Nothing is on today.<template v-if="!notActive(level)"> Plan something in <RouterLink :to="pageIn(level, 'schedule')">Schedule</RouterLink>.</template></p>
    <div v-else-if="entries.length"><RouterLink class="button small" :to="pageIn(level, 'schedule')">Open the schedule</RouterLink></div>
  </PartCard>
</template>
