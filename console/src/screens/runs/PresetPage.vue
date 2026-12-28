<script setup lang="ts">
// A preset: the call it keeps, in the form of its operation, to run as it is or with other
// params. One of personal's is only read in a tenant: Use here takes a copy, to run there.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import ValueTable from '../../components/ValueTable.vue'
import { labelOf, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import PinButton from '../artifacts/PinButton.vue'
import { useVisit } from '../artifacts/visit'
import type { Made } from '../search/form'
import RunForm from '../search/RunForm.vue'
import SafetyPill from '../search/SafetyPill.vue'
import MadeFrom from '../use/MadeFrom.vue'
import UseHere from '../use/UseHere.vue'
import type { Preset } from './shapes'

const props = defineProps<{ level: string; name: string }>()
const isPersonals = computed(() => props.level !== 'personal' && props.name.startsWith('personal:'))
useTitle(() => props.name)

const preset = shallowRef<Preset | null>(null)
const visit = useVisit(props.level, () => preset.value?.id)
const { failure } = usePoll<Preset>({
  ask: (signal) => get(inLevel(props.level, 'presets', props.name), {}, signal),
  got: (answer) => { preset.value = answer },
  every: () => null,
  own: 'failure',
})
const form = shallowRef<Made | null>(null)
const { failure: cannotRun } = usePoll<Made | null>({
  ask: (signal) => (isPersonals.value ? Promise.resolve(null) : get<Made>(inLevel(props.level, 'presets', props.name, 'run'), {}, signal)),
  got: (answer) => { form.value = answer },
  every: () => null,
  own: 'failure',
})
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'runs')">Runs and jobs</RouterLink><span>›</span>
      <RouterLink :to="pageIn(level, 'presets')">Presets</RouterLink><span>›</span><span>Preset</span>
    </div>
    <div class="row">
      <h1 class="mono grow">{{ visible(name) }}</h1>
      <PinButton v-if="preset" :level="level" :of="preset" :visit="visit" />
      <UseHere v-if="isPersonals && preset" :level="level" :of="{ ...preset, type: 'preset', kind: null, status: 'active' }" />
    </div>
    <ErrorBox v-if="failure" :issue="failure" />
    <template v-if="preset">
      <div class="row">
        <SafetyPill v-if="form" :of="form" />
        <span class="muted">It calls <code>{{ visible(preset.operation ?? '') }}</code><template v-if="!isPersonals"> in {{ visible(labelOf(level)) }}</template>.</span>
        <RouterLink :to="pageIn(level, 'artifacts', preset.id)">Its tags, status and links</RouterLink>
      </div>
      <p v-if="preset.description">{{ visible(preset.description) }}</p>
      <MadeFrom :id="preset.id" :level="level" />
      <RunForm v-if="form" :level="level" :form="form" :at="['presets', name, 'run']" />
      <template v-else>
        <ErrorBox v-if="cannotRun && !failure" :issue="cannotRun" />
        <section class="card" aria-label="Params">
          <h2>Params <span class="muted small">as they were saved</span></h2>
          <ValueTable v-if="Object.keys(preset.params).length" :values="preset.params" />
          <span v-else class="muted">It gives none.</span>
        </section>
        <p v-if="isPersonals" class="muted">It is Personal’s, and a tenant’s runs use only the tenant’s own: take a copy with Use here, and run that.</p>
      </template>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the preset…</p>
    <RouterLink v-else :to="pageIn(level, 'presets')">See the presets there are</RouterLink>
  </section>
</template>
