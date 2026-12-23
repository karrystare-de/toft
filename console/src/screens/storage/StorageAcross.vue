<script setup lang="ts">
// Storage in Global: what each level takes, and how many scopes it has. Never a name.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { humanSize } from '../../size'
import type { Used } from './shapes'

const REST = 1500 // ms, while sizes are on their way
async function count(level: string, signal: AbortSignal, say: (text: string) => void): Promise<string> {
  for (;;) {
    const { scopes, bytes, left } = await get<Used>(inLevel(level, 'storage', 'used'), {}, signal)
    const said = `${humanSize(bytes)}${left ? ' so far' : ''} · ${scopes} scope${scopes === 1 ? '' : 's'}`
    if (!left) return said
    say(said)
    await new Promise((later) => setTimeout(later, REST))
  }
}
</script>

<template>
  <AcrossLevels title="Storage used, per level" :count="count" :to="(level) => pageIn(level, 'storage')">
    <p>
      Global shows sizes and counts only, never a scope’s name or its files. Pick a level to browse its
      scopes or run its Doctor.
    </p>
  </AcrossLevels>
</template>
