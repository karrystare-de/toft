<script setup lang="ts">
// Where a design becomes something that is built: starts a project from it, and leads to the one
// that implements it once there is one.
import { computed, nextTick, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import type { Change } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { focusIfLost } from '../../focus'
import { visible } from '../../text'
import { endOf } from '../artifacts/address'
import type { Link } from '../artifacts/shapes'
import type { DesignActs } from './design'
import StartBox from './StartBox.vue'

const props = defineProps<{
  level: string; acts: DesignActs
  /** The projects that implement it; null while that isn't known. */
  projects: Link[] | null
  /** Why none can be started here. */
  fixed: string | null
  change: Change
  making: string | null
  /** Whether its key means something else now: the text can't be kept, and asks what to do. */
  keyless: boolean
}>()
const emit = defineEmits<{ links: [] }>()
const router = useRouter()
const design = computed(() => props.acts.design.value)
const starting = props.acts.starting
const stopped = computed(() => design.value?.unfinished_start ?? null)
const [first, others] = [computed(() => (stopped.value ? undefined : props.projects?.[0])), computed(() => (props.projects?.length ?? 1) - 1)]
const says = computed(() => {
  if (!first.value) return stopped.value && !stopped.value.back ? `Go on with the project ${visible(stopped.value.project)}` : 'Start a project from this design'
  return `${visible(first.value.name)}${others.value ? ` and ${others.value} more implement` : ' implements'} this`
})
const cannot = computed(() => (first.value ? null : props.fixed ?? (props.keyless ? 'Its text is not kept yet: see above it why' : null)))
function press(): void {
  if (!first.value) props.acts.startHere()
  else if (others.value) emit('links')
  else void router.push(endOf(props.level, first.value))
}
const button = useTemplateRef('button')
async function closed(): Promise<void> {
  props.acts.startHere(false)
  await nextTick()
  focusIfLost(button.value) // what opened it may be gone
}
</script>

<template>
  <KeyButton v-if="design && (projects || stopped)" ref="button" v-bind="keyless ? { alike: true as const } : { act: 'project' as const }" :look="first ? 'plain' : 'main'" :unavailable="cannot" @press="press">{{ says }}</KeyButton>
  <StartBox v-if="starting && design" :level="level" :design="design" :acts="acts" :projects="projects ?? []" :change="change" :making="making" @close="closed" />
</template>
