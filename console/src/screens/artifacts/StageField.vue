<script setup lang="ts">
// The stage an artifact is in, and a move to another: in any order, as a move never blocks. It is
// picked first and moved by its key, as each step of the arrows in the list would be a run. What is
// still open of a design is said before it goes ahead.
import { computed, ref, useTemplateRef, watch } from 'vue'
import type { Issue } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import StagePill from '../../components/StagePill.vue'
import type { Change } from '../../changes'
import { followLost } from '../../focus'
import { inWords } from '../../text'
import { isAhead } from '../designs/shapes'
import type { Artifact } from './shapes'

const props = defineProps<{ artifact: Artifact; stages: string[]; unfinished: Issue[]; fixed: string | null; change: Change; making: string | null }>()
/** Ideas and designs are kinds of a document, a project is a type of its own. */
const staged = computed(() => props.artifact.type === 'project' || ['idea', 'design'].includes(props.artifact.kind ?? ''))
const picked = ref('')
watch(() => props.artifact.stage, (stage) => { picked.value = stage ?? '' }, { immediate: true })
const other = computed(() => picked.value !== '' && picked.value !== props.artifact.stage)
/** The stage that is asked about, as something is still open. */
const asking = ref<string | null>(null)
watch(picked, () => { asking.value = null })
function move(): void {
  if (props.unfinished.length && isAhead(props.stages, props.artifact.stage, picked.value)) asking.value = picked.value
  else void go(picked.value)
}
function go(stage: string, known: Issue[] = []): Promise<boolean> {
  asking.value = null
  return props.change(
    ['artifacts', props.artifact.id, 'stage'], { stage },
    `${props.artifact.name} is now ${inWords(stage)} (artifacts.set_stage).`, undefined, known.map(({ code }) => code),
  )
}
const list = useTemplateRef('list')
followLost(other, () => list.value) // the button goes once it is moved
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
      <select ref="list" v-model="picked" aria-label="Stage" :disabled="!!fixed">
        <option v-if="!artifact.stage" value="">none yet</option>
        <option v-for="stage in stages" :key="stage" :value="stage">{{ inWords(stage) }}</option>
      </select>
    </label>
    <StagePill v-if="artifact.stage" :stage="artifact.stage" />
    <KeyButton v-if="other" act="setPicked" small look="main" :unavailable="making" @press="move">Move to {{ inWords(picked) }}</KeyButton>
    <ConfirmBox v-if="asking" title="Something of it is still open." keep="Cancel" does="Move anyway" @keep="asking = null" @act="go(asking, unfinished)">
      <ul><li v-for="one in unfinished" :key="one.code"><SaidWords :text="one.message" /></li></ul>
    </ConfirmBox>
  </div>
</template>
