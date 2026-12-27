<script setup lang="ts">
// What each level holds now, a column for each.
import { computed } from 'vue'
import { monthDay } from '../../days'
import { wholeMoment } from '../../time'
import LevelName from './LevelName.vue'
import type { Held, Kind, Numbers } from './shapes'
import { dayOf } from './trends'
import { COMING, lastActive, number, sizeOf } from './words'

const props = defineProps<{ numbers: Numbers }>()
const today = computed(() => dayOf(props.numbers.at))
interface Fact { name: string; of: (one: Held) => string; title?: (one: Held) => string | undefined }

const NOT_KNOWN = 'not known'
const count = (kind: Kind) => (one: Held) => {
  const n = one[kind]
  return n === null ? NOT_KNOWN : number(n)
}
const day = (iso: string) => monthDay(dayOf(iso), today.value)
const FACTS: Fact[] = [
  { name: 'Status', of: (one) => (one.archived_at ? `archived ${day(one.archived_at)}` : one.status), title: (one) => (one.archived_at ? wholeMoment(one.archived_at) : undefined) },
  { name: 'Created', of: (one) => day(one.created_at), title: (one) => wholeMoment(one.created_at) },
  { name: 'Last active', of: (one) => lastActive(props.numbers, one.name), title: (one) => (one.last_active ? wholeMoment(one.last_active) : undefined) },
  { name: 'Storage used', of: stored },
  { name: 'Documents', of: count('documents') },
  { name: 'Tasks', of: tasks },
  { name: 'Projects', of: count('projects') },
  { name: 'Lake tables', of: count('lake_tables') },
  { name: 'Runtimes', of: count('runtimes') },
]
function stored(one: Held): string {
  if (one.bytes === undefined) return COMING
  if (one.bytes === null) return NOT_KNOWN
  return one.bytes || one.unread_folders ? sizeOf(one) : 'nothing yet'
}
function tasks(one: Held): string {
  const all = count('tasks')(one)
  return one.tasks && one.open_tasks !== null ? `${all}, ${one.open_tasks ? number(one.open_tasks) : 'none'} open` : all
}
</script>

<template>
  <section class="group" aria-labelledby="every-facts">
    <h2 id="every-facts">What each level holds</h2>
    <div class="scroll">
      <table class="every-facts">
        <thead>
          <tr><th scope="col"><span class="hidden">Fact</span></th><th v-for="one in numbers.levels" :key="one.name" scope="col"><LevelName :of="one.name" /></th></tr>
        </thead>
        <tbody>
          <tr v-for="fact in FACTS" :key="fact.name">
            <th scope="row">{{ fact.name }}</th>
            <td v-for="one in numbers.levels" :key="one.name" :title="fact.title?.(one)">{{ fact.of(one) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
