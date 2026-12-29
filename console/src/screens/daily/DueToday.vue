<script setup lang="ts">
// The tasks that are late, due today or to chase: the level's and, in a tenant, personal's too. Tasks
// begins with all of them, so the link to the others is to that page as it is.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import LevelDot from '../../components/LevelDot.vue'
import { pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { usePoll } from '../../poll'
import { number } from '../../text'
import { openIn } from '../artifacts/address'
import DuePill from '../tasks/DuePill.vue'
import { inOrder, isPersonals, type Task, titleOf } from '../tasks/tasks'

const SHOWN = 8
const props = defineProps<{ level: string; today: string }>()
const said = shallowRef<{ tasks: Task[]; total: number } | null>(null)
usePoll<{ tasks: Task[]; total: number }>({
  ask: (signal) => get(inLevel(props.level, 'daily', 'due'), {}, signal),
  got: (answer) => { said.value = answer },
  every: () => 30_000,
})
const first = computed(() => [...said.value?.tasks ?? []].sort(inOrder).slice(0, SHOWN))
</script>

<template>
  <section class="card">
    <h2>Tasks due or carried over</h2>
    <div v-for="task in first" :key="task.id" class="row tight">
      <LevelDot v-if="isPersonals(task) && level !== 'personal'" personal />
      <RouterLink class="grow" :to="openIn(level, { id: task.id, type: 'task' })">{{ titleOf(task) }}</RouterLink>
      <DuePill :task="task" :today="today" />
    </div>
    <RouterLink v-if="said && said.total > first.length" class="small" :to="asItIs(pageIn(level, 'tasks'))">And {{ number(said.total - first.length) }} more</RouterLink>
    <p v-if="!first.length" class="muted small">{{ said ? 'Nothing is late or due today.' : 'Asking for the tasks…' }}</p>
  </section>
</template>
