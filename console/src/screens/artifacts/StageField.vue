<script setup lang="ts">
// The stage an artifact is in, and a move to another: in any order, as a move never blocks. It is
// picked first and moved by its key, as each step of the arrows in the list would be a run.
import { computed, ref, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import StagePill from '../../components/StagePill.vue'
import type { Change } from './changes'
import type { Artifact } from './shapes'

const props = defineProps<{ artifact: Artifact; stages: string[]; fixed: string | null; change: Change; making: string | null }>()
const picked = ref('')
watch(() => props.artifact.stage, (stage) => { picked.value = stage ?? '' }, { immediate: true })
const other = computed(() => picked.value !== '' && picked.value !== props.artifact.stage)
const move = () => props.change(
  ['artifacts', props.artifact.id, 'stage'], { stage: picked.value },
  `${props.artifact.name} is now ${picked.value} (artifacts.set_stage).`,
)
</script>

<template>
  <div class="row tight">
    <label class="labelled">
      <span class="muted">Stage</span>
      <select v-model="picked" aria-label="Stage" :disabled="!!fixed">
        <option v-if="!artifact.stage" value="">none yet</option>
        <option v-for="stage in stages" :key="stage">{{ stage }}</option>
      </select>
    </label>
    <StagePill v-if="artifact.stage" :stage="artifact.stage" />
    <KeyButton v-if="other" keys="Alt+M" small look="main" :unavailable="making" @press="move">Move to {{ picked }}</KeyButton>
  </div>
</template>
