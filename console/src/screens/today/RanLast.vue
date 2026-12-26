<script setup lang="ts">
// Of the pipeline or the preset that a task is about: how it ran last, and a button that opens the form
// to run it.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import StatusDot from '../../components/StatusDot.vue'
import { pageIn } from '../../levels'
import { statusLabel } from '../../status'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import { openNamed } from '../artifacts/address'
import type { About } from './shapes'

const props = defineProps<{
  level: string; of: About
  /** The first of its task: the key of the row presses that one. */
  first: boolean
  /** Why nothing can be run here. */
  fixed: string | null
}>()
const emit = defineEmits<{ run: [] }>()
const name = computed(() => visible(props.of.name))
const personal = computed(() => props.level !== 'personal' && props.of.name.startsWith('personal:'))
const cannot = computed(() => (personal.value ? 'It is Personal’s: take a copy of it here to run it' : props.of.last_status === 'running' ? 'It is running now' : props.fixed))
</script>

<template>
  <div class="row tight day-ran small">
    <span class="muted">{{ of.type }}</span>
    <RouterLink class="mono" :to="openNamed(level, of.type, of.name)">{{ name }}</RouterLink>
    <span v-if="!of.known" class="muted">its last run is not known now</span>
    <span v-else-if="!of.last_status" class="muted">it never ran here</span>
    <template v-else>
      <StatusDot :status="of.last_status" />
      <RouterLink v-if="of.last_run" class="plain" :to="pageIn(personal ? 'personal' : level, 'runs', of.last_run)" :title="wholeMoment(of.last_at)">{{ visible(statusLabel(of.last_status)) }} {{ ago(of.last_at) }}</RouterLink>
    </template>
    <KeyButton v-if="first" in-row="run" small :unavailable="cannot" @press="emit('run')">Run…<span class="hidden">: {{ of.type }} {{ name }}</span></KeyButton>
    <KeyButton v-else alike small :unavailable="cannot" @press="emit('run')">Run…<span class="hidden">: {{ of.type }} {{ name }}</span></KeyButton>
  </div>
</template>
