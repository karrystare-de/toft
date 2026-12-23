<script setup lang="ts">
// When a saved query ran last, from where, and how that went when it did not succeed; or what is
// known of one that no run was found of.
import { RouterLink } from 'vue-router'
import StatusPill from '../../components/StatusPill.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { ago, startedAt, wholeMoment } from '../../time'
import { madeBy } from '../runs/filters'
import type { LastRun } from './shapes'

defineProps<{
  level: string
  run: LastRun | undefined
  /** Since when the history was looked at; null: all of it was. */
  since: string | null
}>()
</script>

<template>
  <template v-if="run">
    <div class="row tight">
      <RouterLink :to="pageIn(level, 'runs', run.run_id)" :title="wholeMoment(run.started_at)">{{ ago(run.started_at) }}</RouterLink>
      <StatusPill v-if="run.status !== 'success'" :status="run.status" />
    </div>
    <div class="muted small">{{ visible(madeBy(run)) }}</div>
  </template>
  <span v-else class="muted">{{ since ? `no run since ${startedAt(since)}` : 'no run yet' }}</span>
</template>
