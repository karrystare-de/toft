<script setup lang="ts">
// Today in Global: how much each level's day holds, and never what. What a level can't say is said to be
// not known, and is no 0.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many } from '../tasks/tasks'
import type { Counts } from './shapes'

const KINDS: [keyof Counts, (n: number) => string, string][] = [
  ['due', (n) => `${many(n, 'task')} due`, 'its tasks'], ['late', (n) => `${n.toLocaleString('en')} late`, ''],
  ['running', (n) => `${many(n, 'job')} running`, 'its jobs'], ['failures', (n) => many(n, 'failure'), 'its failures'],
  ['waiting', (n) => `${n.toLocaleString('en')} unsorted`, 'its Inbox'],
]
async function count(level: string, signal: AbortSignal): Promise<string> {
  const counts = await get<Counts>(inLevel(level, 'today', 'counts'), {}, signal)
  const said = KINDS.flatMap(([name, words]) => (counts[name] ? [words(counts[name])] : []))
  const unknown = KINDS.flatMap(([name, , what]) => (counts[name] === null && what ? [what] : []))
  if (!said.length && !unknown.length) return 'nothing due, running, failed or unsorted'
  return [...said, ...(unknown.length ? [`not known: ${unknown.join(', ')}`] : [])].join(' · ')
}
</script>

<template>
  <AcrossLevels title="Each level has its own day" :count="count" :to="(level) => pageIn(level, 'today')">
    <p>Global shows counts only. Pick a level to see its tasks, log, jobs and failures.</p>
  </AcrossLevels>
</template>
