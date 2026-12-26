<script setup lang="ts">
// What stands above the button that runs a call with date words: "`@yesterday` is 24 Dec". Nothing
// while it is `old`, as it is then not what the call has; its place stays, so that nothing jumps.
import { computed } from 'vue'
import { monthDay } from '../../days'
import { visible } from '../../text'
import type { Days } from './days'

const props = defineProps<{ days: Days | null; old: boolean; moved: boolean; does: string }>()
const now = computed(() => props.days?.now ?? '')
const said = computed(() => [...new Map(props.days?.dates.map(({ word, day }) => [word, day])).entries()])
/** The day they count from, when it is not the one it is now: one that was given, or the one of the run it repeats. */
const from = computed(() => (props.days?.today && props.days.today !== now.value ? props.days.today : null))
</script>

<template>
  <div role="status" class="days-said small">
    <p v-if="said.length" :class="{ 'is-old': old }">
      <template v-for="([word, day], n) in said" :key="word">{{ n ? ', ' : '' }}<span class="day-said"><code>{{ visible(word) }}</code> is <b>{{ monthDay(day, now) }}</b></span></template>.
      <template v-if="from">Counted from {{ monthDay(from, now) }}, the <code>today</code> that this call is given; it is {{ monthDay(now, now) }} now.</template>
    </p>
  </div>
  <p v-if="moved" class="small" role="alert">
    <b>Nothing was started.</b> {{ said.length ? 'The days above have just changed: read them' : 'It has no date word any more' }}, then press {{ does }} again.
  </p>
</template>
