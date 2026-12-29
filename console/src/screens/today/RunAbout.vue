<script setup lang="ts">
// The form that runs the pipeline or the preset that something on Today is about: the one of its own
// page, over this one. Nothing runs before its reader says so there.
import { computed, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOpener } from '../../keys'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import RunBox from '../pipelines/RunBox.vue'
import type { Pipeline } from '../pipelines/shapes'
import type { Made } from '../search/form'
import RunForm from '../search/RunForm.vue'

const props = defineProps<{
  level: string; type: 'pipeline' | 'preset'; name: string
  /** Whether a run of it goes on now. */
  going: boolean
}>()
const emit = defineEmits<{ started: [id: string]; cancel: [] }>()
useOpener()
const starts = (id: string) => { emit('started', id); return { came: true } }
const pipeline = shallowRef<Pipeline | null>(null)
const form = shallowRef<Made | null>(null)
const title = computed(() => `Run the ${props.type} ${visible(props.name)}`)
const { failure, now: ask } = usePoll<{ pipeline: Pipeline } | { form: Made }>({
  ask: async (signal) => (props.type === 'pipeline'
    ? { pipeline: await get<Pipeline>(inLevel(props.level, 'pipelines', 'pipeline', props.name), {}, signal) }
    : { form: await get<Made>(inLevel(props.level, 'presets', props.name, 'run'), {}, signal) }),
  got: (said) => {
    if ('pipeline' in said) pipeline.value = said.pipeline
    else form.value = said.form
  },
  every: () => null,
  own: 'all',
})
</script>

<template>
  <RunBox
    v-if="pipeline" :level="level" :pipeline="pipeline" :rev="pipeline.latest" :dry="false" :seeks="null" :read="0" :going="going"
    @started="emit('started', $event)" @cancel="emit('cancel')"
  />
  <FormBox v-else :title="title" @cancel="emit('cancel')">
    <RunForm v-if="form" :level="level" :form="form" :at="['presets', name, 'run']" :title="title" :starts="starts" in-box @cancel="emit('cancel')" />
    <template v-else>
      <ErrorBox v-if="failure" :issue="failure"><KeyButton v-if="failure.passing" act="tryAgain" small @press="ask">Try again</KeyButton></ErrorBox>
      <p v-else class="muted">Asking for its form…</p>
      <div class="row end"><KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton></div>
    </template>
  </FormBox>
</template>
