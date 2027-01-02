<script setup lang="ts">
// An operation or a kit: what it does, its run form (`RunForm`) with the result under it, its
// presets and its last runs; a kit is got as a zip there. One that no page can run says how it starts
// instead.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import PageTitle from '../../components/PageTitle.vue'
import { labelOf, pageIn, withQuery } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { type Form, PLACES } from '../search/form'
import RunForm from '../search/RunForm.vue'
import SafetyPill from '../search/SafetyPill.vue'
import FormCommand from './FormCommand.vue'
import { groupOf, labelOfGroup } from './groups'
import LastRuns from './LastRuns.vue'
import NoForm from './NoForm.vue'
import PresetsOf from './PresetsOf.vue'
import SaveForm from './SaveForm.vue'
import { isAlone, isKit, shortOf, useTools } from './tools'
import ZipCard from './ZipCard.vue'

const props = defineProps<{ level: string; operation: string }>()
const form = shallowRef<Form | null>(null)
const { failure } = usePoll<Form>({
  ask: (signal) => get(inLevel(props.level, 'commands', props.operation), {}, signal),
  got: (answer) => { form.value = answer },
  every: () => null,
  own: 'failure',
})
const { tools, failure: noList } = useTools(() => props.level)
const tool = computed(() => tools.value?.find(({ name }) => name === props.operation) ?? null)
const group = computed(() => (tool.value ? groupOf(tool.value) : props.operation.split('.')[0] ?? ''))
/** The name of the kit that it is. */
const kit = computed(() => (tool.value && isKit(tool.value) ? shortOf(tool.value) : null))
const noForm = computed(() => tool.value?.no_form ?? null)
/** Why there is no form, when the list does not say it better. */
const refused = computed(() => (failure.value && !noForm.value && (tools.value || noList.value) ? failure.value : null))
const about = computed(() => tool.value ?? form.value)
const presets = useTemplateRef('presets')
const last = useTemplateRef('last')
useTitle(() => about.value && props.operation)
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'tools')">Tools</RouterLink><span>›</span>
      <RouterLink :to="withQuery(pageIn(level, 'tools'), { of: group })">{{ visible(labelOfGroup(group)) }}</RouterLink><span>›</span>
      <span class="mono">{{ visible(shortOf({ name: operation })) }}</span>
    </div>
    <div class="row">
      <PageTitle class="mono">{{ visible(operation) }}</PageTitle>
      <template v-if="about">
        <span class="pill is-quiet">{{ tool && isKit(tool) ? 'kit' : 'operation' }}</span>
        <SafetyPill v-if="!tool || !isAlone(tool)" :of="about" />
        <span class="pill is-quiet">{{ tool && isAlone(tool) ? 'runs with uv' : PLACES[about.in].said }}</span>
      </template>
    </div>
    <ErrorBox v-if="refused" :issue="refused" />
    <p v-if="about">{{ visible(about.help) }}</p>
    <template v-if="tool && noForm"><NoForm v-if="!kit" :level="level" :tool="tool" :tools="tools ?? []" /></template>
    <template v-else-if="form">
      <p v-if="form.does === 'loses' && form.tier !== 'S2'" class="small">It may lose something: it asks first.</p>
      <details v-if="form.about" class="about"><summary>More about it</summary><p class="described">{{ visible(form.about) }}</p></details>
    </template>
    <p v-else-if="!failure" class="muted">Asking for its params…</p>
    <RouterLink v-else-if="refused" :to="pageIn(level, 'tools')">Find another operation</RouterLink>
    <div v-if="form || (kit && noForm)" class="with-aside operation">
      <NoForm v-if="tool && noForm" class="grow" :level="level" :tool="tool" :tools="tools ?? []" />
      <RunForm v-else-if="form" class="grow" :level="level" :form="form" :at="['commands', operation, 'start']" @went="last?.now()">
        <template #command="{ typed, show }"><FormCommand :level="level" :operation="operation" :usage="form.usage" :typed="typed" :show="show" /></template>
        <template #acts="{ typed, show }"><SaveForm :level="level" :operation="operation" :fields="form.fields" :typed="typed" :show="show" @saved="presets?.now()" /></template>
      </RunForm>
      <aside class="of-operation" :aria-label="`Of ${visible(operation)} in ${visible(labelOf(level))}`">
        <ZipCard v-if="kit" :level="level" :kit="kit" />
        <template v-if="form && !noForm">
          <PresetsOf ref="presets" :level="level" :operation="operation" />
          <LastRuns ref="last" :level="level" :operation="operation" />
        </template>
      </aside>
    </div>
  </section>
</template>
