<script setup lang="ts">
// A screen in Global: each level with a count, and the way to it. Never a name of what it holds.
import { onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { failureOf } from '../api'
import { labelOf, start } from '../levels'
import { visible } from '../text'

const props = defineProps<{
  title: string
  /** What to ask of a level; when the words it was asked with change, all are asked again. */
  count: (level: string, signal: AbortSignal) => Promise<string>
  asked?: string
  to: (level: string) => string
}>()
const said = ref<Record<string, string>>({})
let leaving = new AbortController()
onBeforeUnmount(() => leaving.abort())

// all at once, so that a busy level holds up no other; it opens no session of a level
watch(() => props.asked, () => {
  leaving.abort()
  const mine = (leaving = new AbortController())
  said.value = {}
  for (const { name } of start.value?.levels ?? []) {
    void props.count(name, mine.signal)
      .then((text) => { if (!mine.signal.aborted) said.value[name] = text })
      .catch((error: unknown) => { if (!mine.signal.aborted) said.value[name] = failureOf(error).message })
  }
}, { immediate: true })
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
