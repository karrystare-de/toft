<script setup lang="ts">
// What got done in the week. A step is here by itself when its task is still open.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import TimeOf from '../../components/TimeOf.vue'
import { pageIn, withQuery } from '../../levels'
import { number } from '../../text'
import { openIn } from '../artifacts/address'
import { partOf, titleOf } from '../tasks/tasks'
import PartCard from '../today/PartCard.vue'
import type { Part } from './week'
import WeekRows from './WeekRows.vue'

const props = defineProps<{ level: string; part: Part<'done'>; today: string }>()
const count = computed(() => (props.part.is?.dropped ? `and ${number(props.part.is.dropped)} dropped` : ''))
const card = useTemplateRef('card')
defineExpose({ box: () => card.value?.box })
</script>

<template>
  <PartCard ref="card" :part="part" title="What got done" :count="count" rows="done">
    <WeekRows v-if="part.is" :rows="part.is.tasks" name="done" :total="part.is.total">
      <template #default="{ row: task }">
        <div :key="task.id" class="week-row" :data-row="task.id">
          <div class="grow">
            <RouterLink class="plain strong" :to="openIn(level, { id: task.id, type: 'task' })">{{ titleOf(task) }}</RouterLink>
            <div v-if="task.part_of" class="muted small">{{ partOf(task) }}</div>
          </div>
          <TimeOf class="muted small" :at="task.closed_at" />
        </div>
      </template>
      <template #cut="{ many }">And <RouterLink :to="withQuery(pageIn(level, 'tasks'), { show: 'list' })">{{ many }} more in Tasks</RouterLink>.</template>
    </WeekRows>
    <p v-if="!part.is?.total && part.whole" class="muted">No task was marked done in this week.</p>
  </PartCard>
</template>
