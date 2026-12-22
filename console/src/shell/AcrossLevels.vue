<script setup lang="ts">
// A screen in Global: each level with a count, and the way to it. Never a name of what it holds.
import { RouterLink } from 'vue-router'
import { useAcross } from '../across'
import { labelOf, start } from '../levels'
import { visible } from '../text'

const props = defineProps<{
  title: string
  /** What to ask of a level; when the words it was asked with change, all are asked again. */
  count: (level: string, signal: AbortSignal) => Promise<string>
  asked?: string
  to: (level: string) => string
}>()
const said = useAcross((level, signal) => props.count(level, signal), () => props.asked ?? '')
</script>

<template>
  <section class="middle">
    <div class="card roomy wide">
      <h1>{{ title }}</h1>
      <slot />
      <div class="levels">
        <RouterLink v-for="level in start?.levels" :key="level.name" class="button level" :to="to(level.name)">
          <b>{{ visible(labelOf(level.name)) }}</b><span class="muted">{{ visible(said[level.name] ?? '…') }}</span>
        </RouterLink>
      </div>
    </div>
  </section>
</template>
