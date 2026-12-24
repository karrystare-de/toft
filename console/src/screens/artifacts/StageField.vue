<script setup lang="ts">
// The stage an artifact is in, and a move to another: in any order, as a move never blocks. It is
// picked first and moved by its key, as each step of the arrows in the list would be a run.
import { computed, ref, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import StagePill from '../../components/StagePill.vue'
import type { Change } from '../../changes'
import { inWords } from '../../text'
import type { Artifact } from './shapes'

const props = defineProps<{ artifact: Artifact; stages: string[]; fixed: string | null; change: Change; making: string | null }>()
/** Ideas and designs are kinds of a document, a project is a type of its own. */
const staged = computed(() => props.artifact.type === 'project' || ['idea', 'design'].includes(props.artifact.kind ?? ''))
const picked = ref('')
watch(() => props.artifact.stage, (stage) => { picked.value = stage ?? '' }, { immediate: true })
const other = computed(() => picked.value !== '' && picked.value !== props.artifact.stage)
const move = () => props.change(
  ['artifacts', props.artifact.id, 'stage'], { stage: picked.value },
  `${props.artifact.name} is now ${inWords(picked.value)} (artifacts.set_stage).`,
)
</script>

<template>
  <p v-if="!staged" class="row tight">
    <span class="muted">Stage</span>
    <StagePill v-if="artifact.stage" :stage="artifact.stage" />
    <span class="muted">{{ artifact.stage ? '' : 'none: ' }}only ideas, designs and projects have a stage</span>
  </p>
  <div v-else class="row tight">
    <label class="labelled">
      <span class="muted">Stage</span>
      <select v-model="picked" aria-label="Stage" :disabled="!!fixed">
        <option v-if="!artifact.stage" value="">none yet</option>
        <option v-for="stage in stages" :key="stage" :value="stage">{{ inWords(stage) }}</option>
      </select>
    </label>
    <StagePill v-if="artifact.stage" :stage="artifact.stage" />
    <KeyButton v-if="other" keys="Alt+M" small look="main" :unavailable="making" @press="move">Move to {{ inWords(picked) }}</KeyButton>
  </div>
</template>
