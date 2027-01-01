<script setup lang="ts">
// Screen 28, its third tab: the calls kept under a name, the level's own and personal's.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import PageTitle from '../../components/PageTitle.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { labelOf, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useKept } from '../../visits'
import RunsTabs from './RunsTabs.vue'
import type { PresetLine } from './shapes'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const presets = shallowRef<PresetLine[] | null>(null)
useKept('presets', presets)
const { failure } = usePoll<{ presets: PresetLine[] }>({
  ask: (signal) => get(inLevel(props.level, 'presets'), {}, signal),
  got: (answer) => { presets.value = answer.presets },
  every: () => 5000,
})
const isPersonals = (one: PresetLine) => one.name.startsWith('personal:')
</script>

<template>
  <section class="page">
    <div><PageTitle>Runs and jobs</PageTitle><div class="muted">The presets of {{ name }}: calls kept under a name, to run again.</div></div>
    <RunsTabs :level="level" :presets="presets?.length ?? null" />
    <div v-if="presets?.length" class="scroll">
      <table class="presets" aria-label="Presets">
        <thead><tr><th scope="col">Preset</th><th scope="col">Operation</th><th scope="col">What it is for</th><th scope="col">Saved</th></tr></thead>
        <tbody>
          <tr v-for="one in presets" :key="one.id" :data-row="one.id">
            <td>
              <RouterLink class="mono strong" :to="pageIn(level, 'presets', one.name)">{{ visible(one.name) }}</RouterLink>
              <div v-if="isPersonals(one)" class="muted under">read-only here: open it for Use here</div>
            </td>
            <td>
              <span v-if="one.operation" class="mono">{{ visible(one.operation) }}</span><span v-else class="muted">not saved whole</span>
              <div v-if="one.about" class="muted under">{{ visible(one.about) }}</div>
            </td>
            <td>{{ visible(one.description ?? '–') }}</td>
            <td><TimeOf :at="one.saved_at" /></td>
          </tr>
        </tbody>
      </table>
    </div>
    <EmptyState v-else-if="presets" :title="`No presets in ${name} yet`">
      <span>Open a run and press Save as preset, or type
        <TypedCommand :command="`--tenant ${level} runs preset_save NAME OPERATION ...`" />.</span>
    </EmptyState>
    <p v-else-if="!failure" class="muted">Asking for the presets of {{ name }}…</p>
    <p class="muted small">
      Open one to run it: its form has the saved params filled in, and asks for what a preset
      never keeps, a secret or a bind value. What runs is a run like any other.
    </p>
  </section>
</template>
