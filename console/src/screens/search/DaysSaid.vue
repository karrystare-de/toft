<script setup lang="ts">
// What stands above the button that runs a call with date words: "`@yesterday` is 24 Dec".
import { computed } from 'vue'
import { monthDay } from '../../days'
import { visible } from '../../text'
import type { Days } from './days'

const props = defineProps<{ days: Days | null; moved: boolean; does: string }>()
const now = computed(() => props.days?.now ?? '')
const said = computed(() => [...new Map(props.days?.dates.map(({ word, day }) => [word, day])).entries()])
/** The day they count from, when it is not the one it is now: one that was given, or the one of the run it repeats. */
const from = computed(() => (props.days?.today && props.days.today !== now.value ? props.days.today : null))
</script>

<template>
  <div role="status" class="days-said small">
    <p v-if="said.length">
      <template v-for="([word, day], n) in said" :key="word">{{ n ? ', ' : '' }}<span class="day-said"><code>{{ visible(word) }}</code> is <b>{{ monthDay(day, now) }}</b></span></template>.
      <template v-if="from">Counted from {{ monthDay(from, now) }}, the <code>today</code> that this call is given; it is {{ monthDay(now, now) }} now.</template>
    </p>
  </div>
  <p v-if="moved" class="small" role="alert">
    <b>Nothing was started.</b> {{ said.length ? 'These days are others than those that stood here.' : 'The days that stood here are no longer part of it.' }} Press {{ does }} again to run it as it is now.
  </p>
</template>
