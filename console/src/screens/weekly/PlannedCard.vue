<script setup lang="ts">
// What has a day to come or a time block in the schedule, up to the end of next week: what the review plans
// shows here.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { near, shortDay } from '../../days'
import { pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { openIn } from '../artifacts/address'
import { partOf, titleOf } from '../tasks/tasks'
import type { Open, PlannedTask } from './shapes'
import WeekRows from './WeekRows.vue'

/** `whole`: all that is open was read, so what has no row is not planned. */
const props = defineProps<{ level: string; planned: Open['planned']; whole: boolean; today: string }>()
const title = computed(() => `Planned until ${shortDay(props.planned.last, props.today)}`)
const day = ({ due, time_block: block }: PlannedTask) => (block ? `time block ${near(block, props.today)}` : near(due ?? '', props.today))
const box = useTemplateRef('box')
defineExpose({ box: () => box.value })
</script>

<template>
  <section ref="box" class="card week-card" tabindex="-1" :aria-label="title" data-rows="planned">
    <h2>{{ title }}</h2>
    <WeekRows :rows="planned.tasks" name="planned" :total="planned.total">
      <template #default="{ row: task }">
        <div :key="task.id" class="week-row" :data-row="task.id">
          <div class="grow">
            <RouterLink class="plain" :to="openIn(level, { id: task.id, type: 'task' })">{{ titleOf(task) }}</RouterLink>
            <div v-if="task.part_of" class="muted small">{{ partOf(task) }}</div>
          </div>
          <span class="muted small">{{ day(task) }}</span>
        </div>
      </template>
      <template #cut="{ many }">And <RouterLink :to="asItIs(pageIn(level, 'tasks'))">{{ many }} more</RouterLink>{{ planned.tasks.length ? ' after that' : ', after that' }}.</template>
    </WeekRows>
    <p v-if="!planned.tasks.length && whole" class="muted">Nothing has a day in that time yet.</p>
  </section>
</template>
