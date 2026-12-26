<script setup lang="ts">
// One initiative in the list: its goal, when it moved last and what that was, and what comes next.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import LevelDot from '../../components/LevelDot.vue'
import { near } from '../../days'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { midnight, wholeMoment } from '../../time'
import { openIn } from '../artifacts/address'
import DuePill from '../tasks/DuePill.vue'
import { isPersonals, titleOf } from '../tasks/tasks'
import { days, isEnded, type Line, movedWhen, nameOf, NAMES, tally } from './initiatives'

const props = defineProps<{
  level: string; one: Line; today: string
  /** Why nothing in this level can be changed. */
  stopped: string | null
}>()
const personal = computed(() => isPersonals(props.one))
const ended = computed(() => isEnded(props.one))
const page = computed(() => pageIn(props.level, 'initiatives', props.one.id))
const next = computed(() => {
  const { next: title, next_id: id, next_status: status, next_due: due } = props.one
  return title !== null && id !== null && status !== null ? { id, title, status, due } : null
})
const waits = computed(() => next.value?.status === 'waiting')
const closed = computed(() => (props.one.closed_at ? near(midnight(new Date(props.one.closed_at)), props.today).replace(/^[a-z]/, (first) => first.toUpperCase()) : ''))
</script>

<template>
  <div class="initiative">
    <div class="what">
      <div class="named">
        <LevelDot :personal="one.level === 'personal'" :read-only="personal" />
        <RouterLink class="strong" :to="page">{{ nameOf(one) }}</RouterLink>
      </div>
      <div class="goal">{{ visible(one.goal) }}</div>
    </div>
    <div class="moved">
      <div class="choices-name bare">{{ ended ? NAMES[one.status] : 'Moved last' }}</div>
      <template v-if="ended">
        <div class="when">{{ closed }}</div>
        <div v-if="one.start" class="muted small">{{ days({ start: one.start, end: null }, today).replace(/,.*/, '') }}</div>
      </template>
      <template v-else>
        <div class="when" :class="{ quiet: one.quiet }" :title="wholeMoment(one.moved_at)">{{ movedWhen(one) }}</div>
        <div class="muted small">{{ visible(one.moved) }}</div>
      </template>
    </div>
    <div class="next-of">
      <div class="choices-name bare">{{ waits ? 'Waiting' : 'Next' }}</div>
      <template v-if="next">
        <RouterLink class="plain strong" :to="openIn(level, { id: next.id, type: 'task' })">{{ titleOf(next) }}</RouterLink>
        <div class="muted small">
          <template v-if="waits">{{ one.waiting_for ? `for ${visible(one.waiting_for)}` : 'It does not say for whom yet.' }}</template>
          <template v-else><DuePill :task="next" :today="today" /> {{ tally(one) }}<template v-if="one.tasks_late > 1">, <b class="high">{{ one.tasks_late }} late</b></template></template>
        </div>
      </template>
      <template v-else>
        <span>{{ one.things || ended ? 'Nothing is open.' : 'Nothing is linked to it yet.' }}</span>{{ ' ' }}
        <RouterLink v-if="!ended && !one.archived && !personal && !stopped" :to="page">{{ one.things ? 'Add its next task' : 'Add its first task' }}</RouterLink>
      </template>
    </div>
  </div>
</template>
