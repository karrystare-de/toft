<script setup lang="ts">
// The weekly review in Global: how much each level's week holds, and never what. What a level can't say
// is said to be not known, and is no 0.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { number } from '../../text'
import type { Counts } from './shapes'

const KINDS: [keyof Counts, string, string][] = [
  ['done', 'done', 'what got done'], ['to_decide', 'to plan or drop', 'what is still open'], ['written', 'written', 'its documents'], ['failed', 'failed', 'its runs'],
]
async function count(level: string, signal: AbortSignal): Promise<string> {
  const counts = await get<Counts>(inLevel(level, 'review', 'counts'), {}, signal)
  // a finished week has nothing left to decide: what came since is the next one's
  const kinds = counts.finished ? KINDS.filter(([name]) => name !== 'to_decide') : KINDS
  const said = kinds.flatMap(([name, words]) => (counts[name] ? [`${number(Number(counts[name]))} ${words}`] : []))
  const unknown = kinds.flatMap(([name, , what]) => (counts[name] === null ? [what] : []))
  if (counts.finished) said.unshift('finished')
  if (counts.finished === null) unknown.push('whether it is finished')
  if (!said.length && !unknown.length) return 'nothing done, open, written or failed'
  return [...said, ...(unknown.length ? [`not known: ${unknown.join(', ')}`] : [])].join(' · ')
}
</script>

<template>
  <AcrossLevels title="Each level reviews its own week" :count="count" :to="(level) => pageIn(level, 'review')">
    <p>Global shows counts only, of this week. Pick a level to plan or drop what is still open there.</p>
  </AcrossLevels>
</template>
