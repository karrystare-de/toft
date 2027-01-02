<script setup lang="ts">
// Screen 1, which the day starts on: today's schedule, the tasks that are due or carried over, today's
// log, what runs and what failed, and what else needs a look. Looking at it makes nothing and is no run. Each part is asked
// for by itself (`parts.ts`).
//
// Another part is a line in `parts.ts` and a card here: see plugins/day/README.md.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { type Failure, get, inLevel, post } from '../../api'
import { useChanges, useOneAtATime } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import PageTitle from '../../components/PageTitle.vue'
import { longDay, near, plus } from '../../days'
import { useKey } from '../../keys'
import { notActive, pageIn } from '../../levels'
import { attempt, changed, tell } from '../../notices'
import { askAgain } from '../../poll'
import { inRow } from '../../rows'
import { many, number, visible } from '../../text'
import type { Told } from '../../undos'
import { useKept } from '../../visits'
import type { Started } from '../daily/shapes'
import { unmake } from '../documents/changes'
import { madeNow } from '../documents/fresh'
import { useRerun } from '../runs/again'
import RerunRun from '../runs/RerunRun.vue'
import { fixedAt, saidOfStatus, saidOfUpdate, type StatusSet, type Task, titleOf, type Updated } from '../tasks/tasks'
import BackupCard from './BackupCard.vue'
import FailuresCard from './FailuresCard.vue'
import InboxCard from './InboxCard.vue'
import LogCard from './LogCard.vue'
import { type Part, useDay, WORDS } from './parts'
import PipelinesCard from './PipelinesCard.vue'
import { lineOf, standing, wordsOf } from './plan'
import ReviewCard from './ReviewCard.vue'
import RunAbout from './RunAbout.vue'
import RunningCard from './RunningCard.vue'
import ScheduleCard from './ScheduleCard.vue'
import type { About, Answer, Log, PlanLine, Ticked } from './shapes'
import StartCard from './StartCard.vue'
import { sayEnd } from './started'
import TasksCard from './TasksCard.vue'
import { useTicks } from './ticks'
import UpdateBox from './UpdateBox.vue'
import { useLooked } from './visit'

const props = defineProps<{ level: string }>()
const { level } = props // the page is made anew for each
const router = useRouter()
const { today, week, parts, ask } = useDay(level)
const { looks } = useLooked(level, parts.failures)
const stopped = computed(() => notActive(level))

// -- the line under the title ---------------------------------------------------------------------

/** What a part says now; what it said before it failed is on its card, with when that was. */
const now = <N extends 'tasks' | 'failures' | 'running'>(name: N): Part<N>['is'] => (parts[name].failure ? null : (parts[name] as Part<N>).is)
const NONE = { tasks: 'late', failures: 'failed', running: 'running' }
const HEAD = Object.keys(NONE) as (keyof typeof NONE)[]
/** How many failed and ran well since: the line has them as a button, which opens them in the card. */
const mended = computed(() => now('failures')?.mended ?? 0)
/** The line up to there, and what comes after it. */
const line = computed(() => {
  const { late = 0, to_chase = 0 } = now('tasks') ?? {}
  const [toLookAt, going] = [now('failures')?.total ?? 0, now('running')?.total ?? 0]
  const counts = [
    late ? `${many(late, 'task')} late` : '', to_chase ? `${number(to_chase)} to chase` : '',
    toLookAt ? `${many(toLookAt, 'failure')} to look at` : '',
  ].filter(Boolean)
  const isSaid = counts.length > 0 || mended.value > 0 || going > 0
  const here = HEAD.filter((name) => !parts[name].notHere)
  const failed = here.filter((name) => parts[name].failure)
  const lacks = here.filter((name) => !parts[name].failure && parts[name].is && !parts[name].whole)
  const asking = here.some((name) => !parts[name].failure && (!parts[name].is || parts[name].old))
  const none = here.map((name) => NONE[name]).join(', ').replace(/, (?=[^,]*$)/, ' or ')
  const before = [...(today.value ? [longDay(today.value), `week ${week.value}`] : []), ...counts]
  const after = [
    ...(going ? [`${many(going, 'job')} running`] : []),
    ...(failed.length ? [`not known now: the ${failed.map((name) => WORDS[name]).join(', the ')}`] : []),
    ...(lacks.length ? [`not all known: the ${lacks.map((name) => WORDS[name]).join(', the ')}`] : []), ...(asking ? ['asking…'] : []),
    ...(isSaid || failed.length || lacks.length || asking || !none ? [] : [`nothing ${none}`]),
  ]
  return mended.value ? { before: before.join(' · '), after: after.join(' · ') } : { before: [...before, ...after].join(' · '), after: '' }
})
const withMended = ref(false)
useKept('the day: failures that ran well since', withMended)
const failuresCard = useTemplateRef('failuresCard')
function turnMended(): void {
  withMended.value = !withMended.value
  if (withMended.value) void failuresCard.value?.toMended()
}

// -- a tick, and a day later ------------------------------------------------------------------------

const { changeOf, inTurn: done, makingOf } = useChanges(() => level, () => ask('tasks', 'log'))
const { isGoing: ticking, once } = useTicks()
const fixed = (task: Task) => fixedAt(level, task)
type Refused = (failure: Failure) => void
/** Tick a line as it stood on `day`, and with it the one task that it is about: one act, with one Undo. */
const tick = (one: PlanLine, day = parts.log.day, refused?: Refused) => {
  const { line, key, closes } = one
  const task = one.tasks?.find(({ id }) => id === closes)
  return once(standing(one), closes, () => done<Ticked>(['today', 'tick'], { line, day, key, closes: closes ?? '' }, ({ next_due: next, subtasks_open: open, already }) => {
    if (already) return ''
    if (!task) return `Ticked “${visible(wordsOf(one).trim())}” in the plan (day.tick).`
    const more = [next && `The next one is due ${near(next, today.value)}.`, open && `${many(open, 'subtask is', 'subtasks are')} still open.`].filter(Boolean).join(' ')
    return `“${titleOf(task)}” is done, and ticked in the plan (day.tick).${more ? ` ${more}` : ''}`
  }, refused))
}
/** Mark it done; a line of the plan of `log` that is all about it is ticked too. */
function finish(task: Task, log: Log | null | undefined, day = parts.log.day, refused?: Refused): Promise<boolean> {
  const its = stopped.value || log?.read_only ? undefined : lineOf(log?.plan ?? [], task.id)
  if (ticking(task.id)) return Promise.resolve(false)
  if (its) return tick(its, day, refused)
  return once(task.id, task.id, () => done<StatusSet>(['tasks', 'status'], { status: 'done', tasks: [task.id] }, (answer) => saidOfStatus(answer, today.value), refused))
}
/** The same from a run's notice. This page may be left by then: the plan is the one of now, and the page
 * that shows asks again. */
async function finishLater(task: Task, refused: Refused): Promise<void> {
  const now = await get<Answer<'log'>>(inLevel(level, 'today', 'log')).catch(() => null)
  if (await finish(task, now?.log, now?.day, refused)) askAgain()
}
const later = (task: Task) => {
  const asked = { due: plus(today.value, 1) }
  return changeOf<Updated>(task.id, ['tasks', task.id, 'update'], asked, (answer) => saidOfUpdate(asked, answer, today.value))
}

// -- the daily log ------------------------------------------------------------------------------------

const { alone, making: starting } = useOneAtATime()
/** Open today's log, which makes it the first time, on its own page: that offers what the last one left. */
const openLog = () => alone(async () => {
  const log = parts.log.is
  if (log?.id) return void await router.push(pageIn(level, 'daily'))
  let done: (Started & Told) | undefined
  if (!await attempt(async () => (done = await post<Started & Told>(inLevel(level, 'daily', 'start'), {}))) || !done) return void await ask('log')
  const { id, made } = done
  madeNow(id)
  if (made) changed('Started today’s log from the daily log template (docs.daily).', unmake(done, level, id, askAgain))
  else tell('Today’s log was started elsewhere already: this is it.')
  await router.push(pageIn(level, 'daily'))
})
const { inTurn } = useChanges(() => level, () => ask('log'))
const addLine = (text: string) => inTurn<{ at: string }>(['today', 'line'], { text }, 'Added the line to today’s log (docs.daily_line).')
const logCard = useTemplateRef('logCard')
const noLog = computed(() => {
  const log = parts.log.is
  if (stopped.value || !log) return stopped.value ?? 'Whether today has a log is not known now'
  return log.id && log.status === 'active' && !log.read_only ? null : 'There is no log for today to write in yet'
})

// -- what runs, and what failed -----------------------------------------------------------------------

const about = shallowRef<{ type: About['type']; name: string; task?: Task } | null>(null)
const isGoing = (name: string) => !!parts.running.is?.runs.some((run) => run.operation === 'pipeline.run' && run.about === name)
function started(id: string): void {
  const of = about.value
  if (of) void sayEnd(level, id, of, { router, finish: finishLater, went: () => void ask('running', 'tasks', 'pipelines', 'failures') })
}
const { of: rerun, busy, start: again, done: rerunDone } = useRerun()
const wentAgain = () => void ask('running', 'failures')
const { changeOf: say, makingOf: saying } = useChanges(() => level, () => ask('failures'))
const seen = (runs: string[], one: string) => say<{ seen: number }>(one, ['today', 'seen'], { runs, back_to: parts.failures.is?.back_to ?? null }, ({ seen: n }) => `Marked ${many(n, 'failure')} as seen (day.seen).`)

// three lists have something to run in their rows: one key for all, as it is one thing on a page
const run = inRow('run')
useKey(() => 'run', run.press, run)

const review = computed(() => !stopped.value && (!!parts.review.is?.week || !!parts.review.failure)) // while one waits
const telling = ref(false)
const backup = computed(() => !parts.backup.is || !!parts.backup.failure || parts.backup.is.problems.length > 0)
</script>

<template>
  <section class="page" @pointerdown.capture="looks" @focusin="looks">
    <div class="row">
      <div class="grow">
        <PageTitle>Today</PageTitle>
        <div class="muted day-line">{{ line.before }}<template v-if="mended"><template v-if="line.before"> · </template><KeyButton alike look="link" :aria-expanded="withMended" @press="turnMended">{{ number(mended) }} failed and ran well since</KeyButton><template v-if="line.after"> · {{ line.after }}</template></template></div>
      </div>
      <KeyButton act="copyUpdate" @press="telling = true">Copy as update…</KeyButton>
      <RouterLink v-if="!parts.log.is || parts.log.is.id || stopped" class="button" :to="pageIn(level, 'daily')">Open the daily log</RouterLink>
      <KeyButton v-else alike :unavailable="starting" @press="openLog">Open the daily log</KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <RerunRun v-if="rerun" :level="level" :run-id="rerun" :went="wentAgain" @done="rerunDone" />
    <RunAbout v-if="about" :level="level" :type="about.type" :name="about.name" :going="isGoing(about.name)" @started="started" @cancel="about = null" />
    <UpdateBox v-if="telling" :path="inLevel(level, 'today', 'update')" @close="telling = false" />
    <StartCard v-if="level !== 'personal' && !stopped" :level="level" @made="ask('backup', 'pipelines')" />
    <div class="day-parts">
      <div class="day-main">
        <TasksCard :level="level" :part="parts.tasks" :today="today" :fixed="fixed" :ticking="ticking" :making="makingOf" @done="finish($event, parts.log.failure ? null : parts.log.is)" @later="later" @run="({ type, name }, task) => { about = { type, name, task } }" />
        <LogCard ref="logCard" :level="level" :part="parts.log" :today="today" :ticking="ticking" :making="starting" :add="addLine" :tick="tick" @open="openLog" />
      </div>
      <div class="day-runs">
        <RunningCard :level="level" :part="parts.running" />
        <FailuresCard ref="failuresCard" :level="level" :part="parts.failures" :with-mended="withMended" :making="saying" :busy="stopped ?? busy" :no-log="noLog" @again="again" @note="logCard?.note($event)" @seen="seen" />
        <PipelinesCard :level="level" :part="parts.pipelines" @run="about = { type: 'pipeline', name: $event }" />
      </div>
      <div class="day-side">
        <ScheduleCard :level="level" :part="parts.schedule" />
        <InboxCard :level="level" :part="parts.inbox" />
        <ReviewCard v-if="review" :level="level" :part="parts.review" />
        <BackupCard v-if="backup" :level="level" :part="parts.backup" />
      </div>
    </div>
  </section>
</template>
