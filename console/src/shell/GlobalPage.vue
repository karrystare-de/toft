<script setup lang="ts">
// Global: no level's runs or anything else of it, only counts, and the way to each level.
import { computed, onBeforeUnmount, reactive } from 'vue'
import { RouterLink } from 'vue-router'
import { get, failureOf, inLevel } from '../api'
import { labelOf, start } from '../levels'
import { FIRST, GLOBAL, screenAt } from '../screens'
import { countOf, type Counts, midnight } from '../screens/runs/counts'
import { visible } from '../text'

const props = defineProps<{ path?: string }>()
const screen = computed(() => screenAt(props.path || GLOBAL.path) ?? GLOBAL)
const there = computed(() => (screen.value === GLOBAL ? FIRST : screen.value))

const said = reactive<Record<string, string>>({})
const leaving = new AbortController()
onBeforeUnmount(() => leaving.abort())

// one level after another: asking a level opens its session
async function count(): Promise<void> {
  for (const { name } of start.value?.levels ?? []) {
    try {
      const { counts } = await get<Counts>(
        inLevel(name, 'runs', 'counts'), { since: midnight() }, leaving.signal,
      )
      const running = countOf(counts, 'status', 'running')
      said[name] = [
        `${countOf(counts, 'total')} runs today`,
        `${countOf(counts, 'status', 'failed')} failed`,
        ...(running ? [`${running} running`] : []),
      ].join(' · ')
    } catch (error) {
      if (leaving.signal.aborted) return
      said[name] = visible(failureOf(error).message)
    }
  }
}
void count()
</script>

<template>
  <section class="middle">
    <div class="card roomy wide">
      <h1>{{ screen === GLOBAL ? GLOBAL.label : `${there.label}: pick a level` }}</h1>
      <p v-if="screen === GLOBAL">
        This screen is not built yet. Global shows counts only, never a
        tenant's runs or their params. Pick a level to see what it holds.
      </p>
      <p v-else>
        {{ there.label }} belongs to a level. Global shows counts only, never a tenant's runs or
        their params. Pick a level to go on.
      </p>
      <div class="levels">
        <RouterLink
          v-for="level in start?.levels" :key="level.name" class="button level"
          :to="`/l/${encodeURIComponent(level.name)}/${there.path}`"
        >
          <b>{{ visible(labelOf(level.name)) }}</b><span class="muted">{{ said[level.name] ?? '…' }}</span>
        </RouterLink>
      </div>
    </div>
  </section>
</template>
