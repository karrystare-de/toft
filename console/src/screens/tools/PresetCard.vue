<script setup lang="ts">
// One preset to run: what it is for, what it asks for, how it went the last time, and the way to its
// form. One of personal's is copied first, in a box over the page.
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusDot from '../../components/StatusDot.vue'
import { notActive, pageIn } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import type { PresetLine } from '../runs/shapes'
import { givenEachTime, isPersonals, runsAsItIs } from './presets'
import UsePreset from './UsePreset.vue'

/** `named`: with the operation it calls, where that is not said around it. */
defineProps<{ level: string; one: PresetLine; named?: boolean }>()
/** There is one more: personal's was copied. */
const emit = defineEmits<{ saved: [] }>()
const using = ref(false)
</script>

<template>
  <div class="preset">
    <div class="named">
      <LevelDot :personal="isPersonals(one) || level === 'personal'" :read-only="isPersonals(one)" />
      <RouterLink class="mono strong" :to="pageIn(level, 'presets', one.name)">{{ visible(one.name) }}</RouterLink>
    </div>
    <span v-if="one.description" class="clamped">{{ visible(one.description) }}</span>
    <span class="muted small"><template v-if="named && one.operation"><span class="mono">{{ visible(one.operation) }}</span> · </template>{{ visible(givenEachTime(one)) }}</span>
    <div class="row apart">
      <span v-if="one.last_run" class="muted small" :title="wholeMoment(one.last_run_at)"><StatusDot :status="one.last_status ?? ''" /> last run {{ startedAt(one.last_run_at) }}</span>
      <span v-else class="muted small">{{ isPersonals(one) ? 'runs once it is copied' : 'never run here' }}</span>
      <KeyButton v-if="isPersonals(one)" alike small :unavailable="notActive(level)" @press="using = true">Use here<span class="hidden">: {{ visible(one.name) }}</span></KeyButton>
      <RouterLink v-else class="button small" :to="pageIn(level, 'presets', one.name)">{{ !one.asks_for ? 'See why' : runsAsItIs(one) ? 'Run…' : 'Fill in…' }}<span class="hidden">: {{ visible(one.name) }}</span></RouterLink>
    </div>
    <UsePreset v-if="using" :level="level" :name="one.name" @saved="emit('saved')" @done="using = false" />
  </div>
</template>
