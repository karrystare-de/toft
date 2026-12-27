<script setup lang="ts">
// What runs in the level now.
import { shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { pageIn, withQuery } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { soFar } from '../../time'
import type { RunPage } from '../runs/shapes'

const SHOWN = 5
const props = defineProps<{ level: string }>()
const said = shallowRef<RunPage | null>(null)
usePoll<RunPage>({
  ask: (signal) => get(inLevel(props.level, 'runs'), { status: 'running' }, signal),
  got: (answer) => { said.value = answer },
  every: () => 10_000,
})
</script>

<template>
  <section class="card">
    <h2>Running jobs</h2>
    <div v-for="run in said?.runs.slice(0, SHOWN)" :key="run.run_id" class="row tight">
      <StatusDot status="running" />
      <RouterLink class="grow" :to="pageIn(level, 'runs', run.run_id)">{{ visible(run.operation) }}<template v-if="run.about"> {{ visible(run.about) }}</template></RouterLink>
      <span class="muted small">began <TimeOf :at="run.started_at" />, for {{ soFar(run.started_at) }}</span>
    </div>
    <RouterLink v-if="said && said.runs.length > SHOWN" class="small" :to="withQuery(pageIn(level, 'runs'), { status: 'running' })">See every one</RouterLink>
    <p v-if="!said?.runs.length" class="muted small">{{ said ? 'Nothing is running.' : 'Asking what runs…' }}</p>
  </section>
</template>
