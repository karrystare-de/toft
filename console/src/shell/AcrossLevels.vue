<script setup lang="ts">
// A screen in Global: each level with a count, and the way to it. Never a name of what it holds.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { type CountLevel, useAcross } from '../across'
import { labelOf, start } from '../levels'
import type { Place } from '../looking'
import { visible } from '../text'

const props = defineProps<{
  title: string
  /** What to ask of a level; when the words it was asked with change, all are asked again. */
  count: CountLevel
  asked?: string
  to: (level: string) => Place
  /** Personal is not one of them. */
  tenants?: boolean
}>()
const levels = computed(() => (start.value?.levels ?? []).filter(({ name }) => !props.tenants || name !== 'personal'))
const said = useAcross((...asked) => props.count(...asked), () => props.asked ?? '')
</script>

<template>
  <section class="middle">
    <div class="card roomy wide">
      <h1>{{ title }}</h1>
      <slot />
      <div class="levels">
        <RouterLink v-for="level in levels" :key="level.name" :data-row="level.name" class="button level" :to="to(level.name)">
          <b>{{ visible(labelOf(level.name)) }}</b><span class="muted">{{ visible(said[level.name] ?? '…') }}</span>
        </RouterLink>
      </div>
    </div>
  </section>
</template>
