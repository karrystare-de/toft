<script setup lang="ts">
// The runs that failed in the week, and which of them a later one made good.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import SaidWords from '../../components/SaidWords.vue'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { pageIn, withQuery } from '../../levels'
import { number, visible } from '../../text'
import PartCard from '../today/PartCard.vue'
import RefusedLine from '../today/RefusedLine.vue'
import type { Part } from './week'
import WeekRows from './WeekRows.vue'

const props = defineProps<{ level: string; part: Part<'failed'> }>()
const count = computed(() => {
  const { total = 0, still = 0 } = props.part.is ?? {}
  return total ? (still ? `${number(still)} not run well since` : props.part.is?.deleted ? '' : 'all ran well since') : ''
})
const card = useTemplateRef('card')
defineExpose({ box: () => card.value?.box })
</script>

<template>
  <PartCard ref="card" :part="part" title="What failed" :count="count" rows="failed">
    <WeekRows v-if="part.is" :rows="part.is.runs" name="failed" :total="part.is.total">
      <template #default="{ row: run }">
        <div :key="run.run_id" class="week-row" :data-row="run.run_id">
          <StatusDot :status="run.status" />
          <div class="grow">
            <RouterLink class="plain strong" :to="pageIn(level, 'runs', run.run_id)">{{ visible(run.about ? `${run.operation} ${run.about}` : run.operation) }}</RouterLink>
            <div v-if="run.error" class="week-why small"><SaidWords :text="run.error" /></div>
            <div v-if="run.ran_well_run" class="small">Ran well since, <RouterLink :to="pageIn(level, 'runs', run.ran_well_run)"><TimeOf :at="run.ran_well_at" /></RouterLink>.</div>
          </div>
          <span v-if="run.dry_run" class="pill is-dry_run">dry run</span>
          <TimeOf class="muted small" :at="run.ended_at ?? run.started_at" />
        </div>
      </template>
      <template #cut="{ many }">And <RouterLink :to="withQuery(pageIn(level, 'runs'), { status: 'failed' })">{{ many }} more among the runs</RouterLink>.</template>
    </WeekRows>
    <p v-if="part.is?.deleted" class="muted"><SaidWords :text="part.is.deleted" /></p>
    <p v-else-if="!part.is?.total && part.whole" class="muted">Nothing failed in this week.</p>
    <RefusedLine :level="level" :calls="part.is?.refused" />
  </PartCard>
</template>
