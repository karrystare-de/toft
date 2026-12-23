<script setup lang="ts">
// A preset: the call it keeps, in the form of its operation, to run as it is or with other
// params. One of personal's is only read in a tenant, and copied into it to run there.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ValueTable from '../../components/ValueTable.vue'
import { labelOf, notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { DOES, type Made } from '../search/form'
import RunForm from '../search/RunForm.vue'
import { saidSaved } from './again'
import SavePreset from './SavePreset.vue'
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

const copying = ref(false)
function copied(saved: Saved): void {
  copying.value = false
  saidSaved(props.level, saved)
  void router.push(pageIn(props.level, 'presets', saved.name))
}
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'runs')">Runs and jobs</RouterLink><span>›</span>
      <RouterLink :to="pageIn(level, 'presets')">Presets</RouterLink><span>›</span><span>Preset</span>
    </div>
    <div class="row">
      <h1 class="mono grow">{{ visible(name) }}</h1>
      <KeyButton v-if="isPersonals && preset" keys="Alt+P" look="main" :unavailable="notActive(level)" @press="copying = true">Copy into {{ visible(labelOf(level)) }}</KeyButton>
    </div>
    <SavePreset
      v-if="copying && preset" :level="level" :title="`Copy into ${visible(labelOf(level))}`" :called="own" :operation="preset.operation ?? ''" :params="preset.params" :asks="preset.asks_for ?? []" :from="{ of: name }" :described="preset.description"
      @saved="copied" @cancel="copying = false"
    />
    <ErrorBox v-if="failure" :issue="failure" />
    <template v-if="preset">
      <div class="row">
        <span v-if="form" class="pill" :class="form.does === 'loses' ? 'is-failed' : 'is-quiet'">{{ DOES[form.does] ?? '' }}</span>
        <span class="muted">It calls <code>{{ visible(preset.operation ?? '') }}</code><template v-if="!isPersonals"> in {{ visible(labelOf(level)) }}</template>.</span>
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
