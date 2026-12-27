<script setup lang="ts">
// On the page of a tenant's copy: what of personal's it was made of, and the way to what changed
// there since. The copy stays as it is, whatever becomes of that one.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import TimedWords from '../../components/TimedWords.vue'
import { withQuery } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import CompareBox from '../documents/CompareBox.vue'
import { openIn } from '../artifacts/address'
import { type Original, revisionOf } from './shapes'

const props = defineProps<{ level: string; id: string }>()
const mayBeOne = computed(() => props.level !== 'personal' && !props.id.startsWith('personal:'))
const original = shallowRef<Original | null>(null)
usePoll<{ original: Original | null }>({
  ask: (signal) => (mayBeOne.value ? get(inLevel(props.level, 'made-from', props.id), {}, signal) : Promise.resolve({ original: null })),
  got: (answer) => { original.value = answer.original },
  every: () => null,
  whenShown: true, // it may have been changed in another tab
  key: () => `${props.level} ${props.id}`,
})
/** Where its two revisions stand side by side: a document's do in a box here, and a preset has one. */
const compared = computed(() => {
  const of = original.value
  return of?.name && ['query', 'pipeline'].includes(of.type ?? '') ? withQuery(openIn(props.level, of), { tab: 'revisions', from: of.revision, to: of.newest }) : null
})
const comparing = ref(false)
</script>

<template>
  <div v-if="original" class="small">
    <template v-if="original.name">Copied from <RouterLink :to="openIn(level, original)">{{ visible(original.name) }}</RouterLink>, <TimedWords :text="visible(revisionOf(original.type, original.revision))" />.</template>
    <template v-else-if="original.why">Copied from something of Personal’s that can’t be read now.</template>
    <template v-else>Copied from something of Personal’s that is gone now.</template>
    {{ ' ' }}<template v-if="original.name && original.status !== 'active'">That one is {{ visible(original.status) }} now.</template>
    <template v-if="original.changed">
      It changed there since, and this copy stays as it is:
      <RouterLink v-if="compared" :to="compared">see the change</RouterLink>
      <KeyButton v-else-if="original.type === 'document'" alike look="bare" class="line-link" @press="comparing = true">See the change</KeyButton>
      <span v-else><TimedWords :text="visible(revisionOf(original.type, original.newest ?? ''))" /></span>.
    </template>
    <template v-if="original.why">{{ original.name ? ' toft can’t tell whether it changed there since. ' : ' ' }}{{ visible(original.why) }}</template>
    <CompareBox
      v-if="comparing" :id="original.id" :level="level" :a="Number(original.revision)" :b="Number(original.newest)"
      :title="`${visible(original.name ?? '')}: ${revisionOf(original.type, original.revision)} → ${revisionOf(original.type, original.newest ?? '')}`" @close="comparing = false"
    />
  </div>
</template>
