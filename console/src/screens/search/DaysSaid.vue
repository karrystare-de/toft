<script setup lang="ts">
// What stands above the button that runs a call with date words: "`@yesterday` is 24 Dec". Nothing
// while it is `old`, as it is then not what the call has; its place stays, so that nothing jumps.
// `failed`: why the days can't be read.
import { computed } from 'vue'
import type { Failure } from '../../api'
import DayWords from '../../components/DayWords.vue'
import SaidWords from '../../components/SaidWords.vue'
import { monthDay } from '../../days'
import type { Days } from './days'

const props = defineProps<{ days: Days | null; old: boolean; moved: boolean; failed: Failure | null; does: string }>()
const now = computed(() => props.days?.now ?? '')
const said = computed(() => props.days?.dates ?? [])
/** The day they count from, when it is not the one it is now: one that was given, or the one of the run it repeats. */
const from = computed(() => (props.days?.today && props.days.today !== now.value ? props.days.today : null))
</script>

<template>
  <div role="status" class="days-said small">
    <p v-if="said.length" :class="{ 'is-old': old }">
      <DayWords :dates="said" :now="now" />.
      <template v-if="from">Counted from {{ monthDay(from, now) }}, the <code>today</code> that this call is given; it is {{ monthDay(now, now) }} now.</template>
    </p>
    <p v-if="failed"><b>The days of its date words can’t be read now:</b> <SaidWords :text="`${failed.message}. ${failed.hint ?? ''}`" /> It starts once they stand here.</p>
  </div>
  <p v-if="moved" class="small" role="alert">
    <b>Nothing was started.</b> {{ said.length ? 'The days above are new: read them' : 'It has no date word any more' }}, then press {{ does }} again.
  </p>
</template>
