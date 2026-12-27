<script setup lang="ts">
// When a saved query ran last, from where, and how that went when it did not succeed; or what is
// known of one that no run was found of.
import { RouterLink } from 'vue-router'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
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
      <RouterLink :to="pageIn(level, 'runs', run.run_id)"><TimeOf :at="run.started_at" /></RouterLink>
      <StatusPill v-if="run.status !== 'success'" :status="run.status" />
    </div>
    <div class="muted small">{{ visible(madeBy(run)) }}</div>
  </template>
  <span v-else class="muted"><template v-if="since">no run since <TimeOf :at="since" /></template><template v-else>no run yet</template></span>
</template>
