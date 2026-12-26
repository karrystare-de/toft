<script setup lang="ts">
// Whether what was typed is kept, in a few words. It is told as kept only once the server has it.
import { awayIn, isAwayNow } from '../api'
import { startedAt, wholeMoment } from '../time'
import type { State } from '../typed'

defineProps<{
  state: State<object>
  /** Say too what Esc does with it, in its form. */
  esc?: boolean
}>()
</script>

<template>
  <b v-if="state.phase === 'failing' && state.isPartly">Not all of it is kept.</b>
  <b v-else-if="state.phase === 'failing' && state.failure && isAwayNow(state.failure)">Not kept. {{ awayIn(state.failure) }}.</b>
  <b v-else-if="state.phase === 'failing' || state.phase === 'apart'">Not kept.</b>
  <template v-else-if="state.phase !== 'kept'">It is being kept…</template>
  <template v-else-if="state.keptAt">Kept as its draft <span :title="wholeMoment(state.keptAt)">{{ startedAt(state.keptAt) }}</span>.</template>
  <slot v-else />
  <template v-if="esc && (state.phase === 'failing' || state.phase === 'apart')"> Esc closes this, and what you typed stays on this page.</template>
  <template v-else-if="esc"> Esc keeps what you typed, and closes this.</template>
</template>
