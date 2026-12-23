<script setup lang="ts">
// The presets to run: what each is for, what it asks for, and how it went the last time.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusDot from '../../components/StatusDot.vue'
import { followLost } from '../../focus'
import { notActive, pageIn } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { byUse, givenEachTime, isPersonals, usePresets } from './presets'
import UsePreset from './UsePreset.vue'

const props = defineProps<{ level: string }>()
const { presets, now } = usePresets(() => props.level)
const SHOWN = 8
const shown = computed(() => byUse(presets.value ?? []).slice(0, SHOWN))
const using = ref<string | null>(null)
const box = useTemplateRef('box')
followLost(shown, () => box.value?.querySelector('a')) // it was archived elsewhere
</script>

<template>
  <section ref="box" class="group" aria-label="Your presets">
    <div class="row">
      <h2>Your presets</h2>
      <RouterLink v-if="presets && presets.length > SHOWN" class="small" :to="pageIn(level, 'presets')">All {{ presets.length }} presets</RouterLink>
    </div>
    <div v-if="shown.length" class="preset-cards">
      <article v-for="one in shown" :key="one.id" class="card">
        <div class="named">
          <LevelDot :personal="isPersonals(one) || level === 'personal'" :read-only="isPersonals(one)" />
          <RouterLink class="mono strong" :to="pageIn(level, 'presets', one.name)">{{ visible(one.name) }}</RouterLink>
        </div>
        <span v-if="one.description" class="clamped">{{ visible(one.description) }}</span>
        <span class="muted small"><span v-if="one.operation" class="mono">{{ visible(one.operation) }}</span> · {{ visible(givenEachTime(one)) }}</span>
        <div class="row apart">
          <span v-if="one.last_run" class="muted small" :title="wholeMoment(one.last_run_at)"><StatusDot :status="one.last_status ?? ''" /> last run {{ startedAt(one.last_run_at) }}</span>
          <span v-else class="muted small">{{ isPersonals(one) ? 'runs once it is copied' : 'never run here' }}</span>
          <KeyButton v-if="isPersonals(one)" alike small :unavailable="notActive(level)" @press="using = one.name">Use here<span class="hidden">: {{ visible(one.name) }}</span></KeyButton>
          <RouterLink v-else class="button small" :to="pageIn(level, 'presets', one.name)">{{ one.asks_for?.length ? 'Fill in…' : one.asks_for ? 'Run…' : 'See why' }}<span class="hidden">: {{ visible(one.name) }}</span></RouterLink>
        </div>
      </article>
    </div>
    <div v-else-if="presets" class="none">No presets yet. Fill in a form below and press “Save as preset…”: next time it is one click here.</div>
    <UsePreset v-if="using" :level="level" :name="using" @saved="now" @done="using = null" />
  </section>
</template>
