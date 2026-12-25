<script setup lang="ts">
// Runtimes in Global: how many each level has, and what they and its package store take.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { humanSize } from '../../size'
import { many, number } from '../lakes/words'

const REST = 1500 // ms, while sizes are on their way
interface Count { runtimes: number; found: number; bytes: number; left: number }
async function count(level: string, signal: AbortSignal, say: (text: string) => void): Promise<string> {
  for (;;) {
    const { runtimes, found, bytes, left } = await get<Count>(inLevel(level, 'runtimes', 'count'), {}, signal)
    const said = `${many(runtimes, 'runtime')} · ${humanSize(bytes)}${left ? ' so far' : ''}${found ? ` · ${number(found)} to look at` : ''}`
    if (!left) return said
    say(said)
    await new Promise((later) => setTimeout(later, REST))
  }
}
</script>

<template>
  <AcrossLevels title="Runtimes belong to a level" :count="count" :to="(level) => pageIn(level, 'runtimes')">
    <p>Each level has its own runtimes and its own package store. Global shows how many there are and what they take, never their names.</p>
  </AcrossLevels>
</template>
