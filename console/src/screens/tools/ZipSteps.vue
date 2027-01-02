<script setup lang="ts">
// A zip that is being made, step by step: what is here, what comes, and what is still to do.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { humanSize } from '../../size'
import { cannotStop, type Going, type Part, partNamed, saysOf, stopZip } from './zips'

const props = defineProps<{ level: string; going: Going }>()
interface Step { name: string; is: 'done' | 'now' | 'later'; far: string; share: number | null }
const FAR: Record<Part['state'], (part: Part) => string> = {
  there: () => 'toft had it',
  whole: ({ bytes, got }) => humanSize(bytes ?? got),
  coming: ({ bytes, got }) => (bytes === null ? `${humanSize(got)} so far` : `${humanSize(got)} of ${humanSize(bytes)}`),
  waits: ({ bytes }) => (bytes === null ? '' : humanSize(bytes)),
}
const MARKS = { done: '✓', now: '›', later: '·' }
const SAID = { done: 'Done', now: 'Now', later: 'Still to come' } // for who does not see the mark
const steps = computed((): Step[] => [
  { name: 'The kit’s own files', is: 'done', far: '', share: null },
  ...props.going.parts.filter(({ bytes }) => bytes !== 0).map((part): Step => ({
    name: partNamed(part), far: FAR[part.state](part), is: part.state === 'coming' ? 'now' : part.state === 'waits' ? 'later' : 'done',
    share: part.state === 'coming' && part.bytes ? Math.min(100, (100 * part.got) / part.bytes) : null,
  })),
  { name: 'The zip and its checksum', is: props.going.step === 'packing' ? 'now' : 'later', far: '', share: null },
])
</script>

<template>
  <div class="stack">
    <b>Being made: {{ saysOf(going) }}</b>
    <ul class="zip-steps">
      <li v-for="step in steps" :key="step.name" :class="`is-${step.is}`">
        <span class="zip-mark" aria-hidden="true">{{ MARKS[step.is] }}</span><span class="grow"><span class="hidden">{{ SAID[step.is] }}: </span>{{ step.name }}</span><span class="muted small">{{ step.far }}</span>
        <svg v-if="step.share !== null" class="bar" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true"><rect width="100" height="4" class="bar-all" /><rect :width="step.share" height="4" /></svg>
      </li>
    </ul>
    <p class="muted small">It goes on when you leave this page. The parts are kept, so the next zip needs no download.</p>
    <div class="row"><KeyButton act="stopReading" data-zip="stop" :unavailable="cannotStop(going)" @press="stopZip(level)">Stop it</KeyButton></div>
  </div>
</template>
