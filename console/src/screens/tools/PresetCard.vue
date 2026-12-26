<script setup lang="ts">
// One preset to run: what it is for, what it asks for, how it went the last time, and the way to its
// form. Of one of personal's a copy is taken first (`UseHere`).
import { RouterLink } from 'vue-router'
import LevelDot from '../../components/LevelDot.vue'
import StatusDot from '../../components/StatusDot.vue'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { openNamed } from '../artifacts/address'
import type { PresetLine } from '../runs/shapes'
import UseHere from '../use/UseHere.vue'
import { givenEachTime, isPersonals, runsAsItIs } from './presets'

/** `named`: with the operation it calls, where that is not said around it. */
defineProps<{ level: string; one: PresetLine; named?: boolean }>()
/** There is one more, a copy of personal's, or that one was taken back. */
const emit = defineEmits<{ saved: [] }>()
</script>

<template>
  <div class="preset">
    <div class="named">
      <LevelDot :personal="isPersonals(one) || level === 'personal'" :read-only="isPersonals(one)" />
      <RouterLink class="mono strong" :to="openNamed(level, 'preset', one.name)">{{ visible(one.name) }}</RouterLink>
    </div>
    <span v-if="one.description" class="clamped">{{ visible(one.description) }}</span>
    <span class="muted small"><template v-if="named && one.operation"><span class="mono">{{ visible(one.operation) }}</span> · </template>{{ visible(givenEachTime(one)) }}</span>
    <div class="row apart">
      <span v-if="one.last_run" class="muted small" :title="wholeMoment(one.last_run_at)"><StatusDot :status="one.last_status ?? ''" /> last run {{ startedAt(one.last_run_at) }}</span>
      <span v-else class="muted small">{{ isPersonals(one) ? 'runs once it is copied' : 'never run here' }}</span>
      <UseHere v-if="isPersonals(one)" :level="level" :of="{ ...one, type: 'preset', kind: null, status: 'active' }" many @made="emit('saved')" />
      <RouterLink v-else class="button small" :to="openNamed(level, 'preset', one.name)">{{ !one.asks_for ? 'See why' : runsAsItIs(one) ? 'Run…' : 'Fill in…' }}<span class="hidden">: {{ visible(one.name) }}</span></RouterLink>
    </div>
  </div>
</template>
