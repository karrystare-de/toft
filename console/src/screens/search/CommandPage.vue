<script setup lang="ts">
// An operation: what it does, and its run form (`RunForm`).
import { shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import { labelOf, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { DOES, type Form } from './form'
import RunForm from './RunForm.vue'

const props = defineProps<{ level: string; operation: string }>()
const form = shallowRef<Form | null>(null)
const { failure } = usePoll<Form>({
  ask: (signal) => get(inLevel(props.level, 'commands', props.operation), {}, signal),
  got: (answer) => { form.value = answer },
  every: () => null,
  own: 'failure',
})
useTitle(() => props.operation)
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'search')">Search and commands</RouterLink><span>›</span><span>Operation</span>
    </div>
    <h1 class="mono">{{ visible(operation) }}</h1>
    <ErrorBox v-if="failure" :issue="failure" />
    <template v-if="form">
      <div class="row">
        <span class="pill" :class="form.does === 'loses' ? 'is-failed' : 'is-quiet'">{{ DOES[form.does] ?? '' }}</span>
        <span class="muted">{{ form.in === 'runtime' ? 'Starts a job in a runtime' : 'Runs in main' }}, in {{ visible(labelOf(level)) }}.</span>
      </div>
      <p>{{ visible(form.help) }}</p>
      <details v-if="form.about" class="about"><summary>More about it</summary><p class="described">{{ visible(form.about) }}</p></details>
      <RunForm :level="level" :form="form" :at="['commands', operation, 'start']" />
    </template>
    <p v-else-if="!failure" class="muted">Asking for its params…</p>
    <RouterLink v-else :to="pageIn(level, 'search')">Find another operation</RouterLink>
  </section>
</template>
