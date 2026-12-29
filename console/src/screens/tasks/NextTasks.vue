<script setup lang="ts">
// What the page starts with: what is late or due today, and beside it what waits on others, by its day.
// Once that day has come it stands in Next too: whom to chase.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import type { Failure } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import { near } from '../../days'
import { useKey } from '../../keys'
import { notActive, pageIn } from '../../levels'
import { inRow, toRow } from '../../rows'
import { number, visible } from '../../text'
import { useKept } from '../../visits'
import DayBox from './DayBox.vue'
import DayPick from './DayPick.vue'
import DuePill from './DuePill.vue'
import { chase, inOrder, isClosed, isPersonals, kindOf, MOST, partOf, type Task, titleOf } from './tasks'

const props = defineProps<{
  level: string; tasks: Task[]; today: string
  /** Why nothing of it can be changed here. */
  fixed: (task: Task) => string | null
  making: string | null
  /** The same for one of them. */
  makingOf: (id: string) => string | null
  /** Give one a day: whether it was done. Why not goes to `refused`. */
  give: (task: Task, day: string, refused: (failure: Failure) => void) => Promise<boolean>
}>()
const emit = defineEmits<{ done: [task: Task]; later: [task: Task]; all: [tasks: Task[], day: string] }>()
const FIRST = 8 // rows, until the reader asks for the others

const left = computed(() => props.tasks.filter((task) => !isClosed(task)).sort(inOrder))
const next = computed(() => left.value.filter((task) => ['late', 'chase', 'today'].includes(kindOf(task, props.today))))
const waits = computed(() => left.value.filter((task) => task.status === 'waiting'))
const all = shallowRef({ next: false, waits: false })
useKept('all', all)
const late = computed(() => next.value.filter((task) => kindOf(task, props.today) === 'late'))
/** What is late and can be changed here. */
const movable = computed(() => late.value.filter((task) => !props.fixed(task)))
const allLate = computed(() => {
  if (movable.value.length > MOST) return `The first ${MOST} late to`
  return movable.value.length < late.value.length ? 'All late but Personal’s to' : 'All late to'
})
const moveAll = (day: string) => emit('all', movable.value.slice(0, MOST), day)
const line = computed(() => {
  const chased = next.value.filter((task) => chase(task, props.today)).length
  const now = next.value.length - late.value.length - chased
  return next.value.length ? [late.value.length ? `${number(late.value.length)} late` : '', now ? `${now} due today` : 'nothing due today', chased ? `${chased} to chase` : ''].filter(Boolean).join(', ') : ''
})
const after = computed(() => left.value.find((task) => task.status !== 'waiting' && !!task.due && task.due > props.today))
const about = (task: Task) =>
  [chase(task, props.today) && titleOf(task), partOf(task), task.repeats && `repeats ${task.repeats}`].filter(Boolean).join(' · ')
// The key of a row's box is Space, as in every list (`rows.ts`).
const box = useTemplateRef('box')
useKey(() => (next.value.length ? 'intoNext' : undefined), () => void toRow(box.value), { does: () => 'To what is late or due today' })
const [tomorrow, giveDay] = [inRow('tomorrow'), inRow('giveDay')]
useKey(() => 'tomorrow', tomorrow.press, tomorrow)
useKey(() => 'giveDay', giveDay.press, giveDay)
const asked = shallowRef<Task | null>(null) // which day?
</script>

<template>
  <div class="cards">
    <section ref="box" class="card double rows" tabindex="-1" aria-label="Next" data-rows="next">
      <div class="row tight"><h2>Next</h2><span class="muted grow">{{ line }}</span><KeyHint v-if="next.length" act="intoNext" said /></div>
      <div v-if="movable.length" class="row tight all-late">
        <span class="muted">{{ allLate }}</span>
        <DayPick :label="allLate" :unavailable="making" @pick="moveAll" @enter="moveAll" />
      </div>
      <div v-for="task in all.next ? next : next.slice(0, FIRST)" :key="task.id" class="next" :data-row="task.id">
        <input
          type="checkbox" :checked="false" :disabled="!!fixed(task)" :title="fixed(task) ?? 'Mark it done'" :aria-label="`Mark done: ${titleOf(task)}`"
          @click.prevent="emit('done', task)"
        >
        <div class="grow">
          <RouterLink class="plain strong" :to="pageIn(level, 'tasks', task.id)">{{ chase(task, today) || titleOf(task) }}</RouterLink>
          <template v-if="isPersonals(task)">{{ ' ' }}<LevelDot personal /></template>
          <div v-if="about(task)" class="muted small">{{ about(task) }}</div>
        </div>
        <DuePill :task="task" :today="today" />
        <KeyButton in-row="tomorrow" small :unavailable="fixed(task) ?? makingOf(task.id)" @press="emit('later', task)">Tomorrow<span class="hidden">: move {{ titleOf(task) }} to tomorrow</span></KeyButton>
        <KeyButton in-row="giveDay" small :unavailable="fixed(task) ?? makingOf(task.id)" @press="asked = task">Day…<span class="hidden">: give {{ titleOf(task) }} a day</span></KeyButton>
      </div>
      <div v-if="next.length > FIRST" :data-rest="all.next ? undefined : ''"><KeyButton alike small @press="all = { ...all, next: !all.next }">{{ all.next ? 'Show fewer' : `Show ${next.length - FIRST} more` }}</KeyButton></div>
      <p v-if="!next.length">
        {{ notActive(level) && !left.length ? 'Nothing is open here.' : 'Nothing is late or due today.' }}
        <RouterLink v-if="after?.due" :to="pageIn(level, 'tasks', after.id)">Next comes “{{ titleOf(after) }}”, due {{ near(after.due, today) }}.</RouterLink>
      </p>
    </section>
    <section class="card rows" tabindex="-1" aria-label="Waiting on others" data-rows="waiting">
      <h2>Waiting on others</h2>
      <div v-for="task in all.waits ? waits : waits.slice(0, FIRST)" :key="task.id" class="next" :data-row="task.id">
        <div class="grow">
          <RouterLink class="plain strong" :to="pageIn(level, 'tasks', task.id)">{{ titleOf(task) }}</RouterLink>
          <template v-if="isPersonals(task)">{{ ' ' }}<LevelDot personal /></template>
          <div class="muted small">{{ task.waiting_for ? `for ${visible(task.waiting_for)}` : 'It does not say for whom yet.' }}</div>
        </div>
        <DuePill v-if="task.due" :task="task" :today="today" />
      </div>
      <div v-if="waits.length > FIRST" :data-rest="all.waits ? undefined : ''"><KeyButton alike small @press="all = { ...all, waits: !all.waits }">{{ all.waits ? 'Show fewer' : `Show ${waits.length - FIRST} more` }}</KeyButton></div>
      <p v-if="!waits.length">Nothing is waiting on anyone.</p>
    </section>
    <DayBox v-if="asked" :level="level" :of="asked.id" :called="`the day of “${titleOf(asked)}”`" :title="`Give “${titleOf(asked)}” a day`" :give="(day, refused) => give(asked!, day, refused)" @close="asked = null" />
  </div>
</template>
