<script setup lang="ts">
// A preset: the call it keeps, in the form of its operation, to run as it is or with other
// params. One of personal's is only read in a tenant, and copied into it to run there.
import { computed, shallowRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ValueTable from '../../components/ValueTable.vue'
import { labelOf, pageIn } from '../../levels'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { DOES, type Made } from '../search/form'
import RunForm from '../search/RunForm.vue'
import { saidSaved } from './again'
import type { Preset, Saved } from './shapes'

const props = defineProps<{ level: string; name: string }>()
const router = useRouter()
const isPersonals = computed(() => props.level !== 'personal' && props.name.startsWith('personal:'))
const own = computed(() => props.name.replace(/^personal:/, ''))
useTitle(() => props.name)

const preset = shallowRef<Preset | null>(null)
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

const { alone, making } = useOneAtATime()
const copy = () => alone(async () => {
  let saved: Saved | undefined
  const done = await attempt(async () => (saved = await post<Saved>(inLevel(props.level, 'presets'), { name: own.value, of: props.name })))
  if (!done || !saved) return
  saidSaved(props.level, saved)
  await router.push(pageIn(props.level, 'presets', saved.name))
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
      <KeyButton v-if="isPersonals && preset" keys="Alt+P" look="main" :unavailable="making" @press="copy">Copy into {{ visible(labelOf(level)) }}</KeyButton>
    </div>
    <ErrorBox v-if="failure" :issue="failure" />
    <template v-if="preset">
      <div class="row">
        <span v-if="form" class="pill" :class="form.does === 'loses' ? 'is-failed' : 'is-quiet'">{{ DOES[form.does] ?? '' }}</span>
        <span class="muted">Runs <code>{{ visible(preset.operation ?? '') }}</code> in {{ visible(labelOf(level)) }}.</span>
        <RouterLink :to="pageIn(level, 'artifacts', preset.id)">Its tags, status and links</RouterLink>
      </div>
      <p v-if="preset.description">{{ visible(preset.description) }}</p>
      <RunForm v-if="form" :level="level" :form="form" :at="['presets', name, 'run']" />
      <template v-else>
        <ErrorBox v-if="cannotRun && !failure" :issue="cannotRun" />
        <section class="card" aria-label="Params">
          <h2>Params <span class="muted small">as they were saved</span></h2>
          <ValueTable v-if="Object.keys(preset.params).length" :values="preset.params" />
          <span v-else class="muted">It gives none.</span>
        </section>
        <p v-if="isPersonals" class="muted">It is personal’s, and a tenant’s runs use only the tenant’s own: copy it, and run the copy.</p>
      </template>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the preset…</p>
    <RouterLink v-else :to="pageIn(level, 'presets')">See the presets there are</RouterLink>
  </section>
</template>
