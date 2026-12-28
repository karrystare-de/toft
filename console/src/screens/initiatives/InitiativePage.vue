<script setup lang="ts">
// One initiative: its goal, what comes next, what moved, and all that belongs to it by what it is.
// Personal's is read-only in a tenant.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { notAdded, useChanges } from '../../changes'
import DraftLine from '../../components/DraftLine.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimedWords from '../../components/TimedWords.vue'
import TypedForGone from '../../components/TypedForGone.vue'
import LevelDot from '../../components/LevelDot.vue'
import SaidWords from '../../components/SaidWords.vue'
import { monthDay } from '../../days'
import { useDraft } from '../../drafts'
import { followLost } from '../../focus'
import { labelOf, pageIn } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { midnight, timed } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import TagsRow from '../artifacts/TagsRow.vue'
import PinButton from '../artifacts/PinButton.vue'
import { useVisit } from '../artifacts/visit'
import CallBox from '../search/CallBox.vue'
import { type Added, isClosed, isPersonals, saidOfAdded, saidOfStatus as saidOfTasks, type StatusSet as TasksSet, type Typed } from '../tasks/tasks'
import {
  days, fixedAt, type Linked, nameOf, NAMES, quoted, saidOfLink, saidOfStatus, saidOfUnlink, type Status, STATUSES, type StatusSet, type TaskLine, type Whole,
} from './initiatives'
import MovesCard from './MovesCard.vue'
import NextCard from './NextCard.vue'
import ThingsCard from './ThingsCard.vue'

const props = defineProps<{ level: string; id: string }>()
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Whole | null>(null)
useKept('initiative', found)
const today = ref(midnight())
const { failure, now } = usePoll<Whole>({
  ask: (signal) => get(inLevel(props.level, 'initiatives', props.id), {}, signal),
  got: (answer) => {
    today.value = midnight()
    found.value = answer
  },
  every: () => 10_000,
  own: 'failure',
})
const GONE = ['INITIATIVE_NOT_FOUND', 'NOT_AN_INITIATIVE']
const gone = computed(() => (GONE.includes(failure.value?.code ?? '') ? failure.value : null))
const one = computed(() => (gone.value ? null : found.value))
const title = computed(() => (one.value ? nameOf(one.value) : ''))
useTitle(() => title.value || undefined)
const visit = useVisit(props.level, () => one.value?.id)

const personal = computed(() => !!one.value && isPersonals(one.value))
const bare = computed(() => one.value?.id.replace(/^personal:/, '') ?? '')
const fixed = computed(() => (one.value ? fixedAt(props.level, one.value) : null))
/** The same of what is done to one that is archived too: bringing it back. */
const stopped = computed(() => (one.value ? fixedAt(props.level, { ...one.value, archived: false }) : null))

const changes = useChanges(() => props.level, now)
const { change, changeOf, inTurn, making, makingOf } = changes
const at = (...path: string[]) => ['initiatives', one.value?.id ?? props.id, ...path]
const setStatus = (to: Status) => change<StatusSet>(at('status'), { status: to }, saidOfStatus)
const toggle = (task: TaskLine) =>
  changeOf<TasksSet>(task.id, ['tasks', 'status'], { status: isClosed(task) ? 'open' : 'done', tasks: [task.id] }, (answer) => saidOfTasks(answer, today.value))
/** One that is refused is named: its reader may have left the field it would come back to. */
const add = (typed: Typed) => inTurn<Added>(
  ['tasks', 'add'], { ...typed, initiative: one.value?.id }, (answer) => saidOfAdded(answer, today.value),
  notAdded(typed.line),
)
const link = (thing: { id: string }) => change<Linked>(at('link'), { things: [thing.id] }, saidOfLink)
const unlink = (thing: { id: string }) => changeOf<Linked>(thing.id, at('unlink'), { things: [thing.id] }, saidOfUnlink)
const archive = () => change(
  ['artifacts', one.value?.id ?? '', 'status'], { status: one.value?.archived ? 'active' : 'archived' },
  one.value?.archived ? `${quoted(title.value)} is back in the list (artifacts.set_status).` : `Archived ${quoted(title.value)}: it is out of the list, and its links stay (artifacts.set_status).`,
)
const awayButton = useTemplateRef('awayButton')
const backButton = useTemplateRef('backButton')
followLost(() => one.value?.archived, () => backButton.value ?? awayButton.value) // each goes as the other comes

const editing = ref(false)
const filled = computed(() => {
  const day = (of: string | null | undefined) => (of ? monthDay(of, today.value) : '')
  return { name: one.value?.name ?? '', goal: one.value?.goal ?? '', start: day(one.value?.start), end: day(one.value?.end) }
})
const editButton = useTemplateRef('editButton')
/** Personal's is typed on in Personal alone. */
const editOf = (of: string) => (props.level !== 'personal' && of.startsWith('personal:')
  ? null : { level: props.level, save: 'work.initiative_update', of, name: `the edit of ${found.value ? nameOf(found.value) : 'this initiative'}` })
const draft = useDraft(() => (one.value ? editOf(one.value.id) : null))
/** The goal that what is typed began from: a save takes the place of that one, and of no other unseen. */
const began = computed(() => String(draft.text?.was.goal ?? filled.value.goal))
const meanwhile = computed(() => draft.text?.texts.goal !== undefined && began.value !== filled.value.goal)
const overIt = () => { if (draft.text) draft.keeper?.typed({ ...draft.text, was: { ...draft.text.was, goal: filled.value.goal } }) }
const saved = (report: Record<string, unknown>) => (report.changed ? `Saved ${quoted(String(report.name))} (work.initiative_update).` : 'Nothing changed: it was so already.')
async function copyLink(): Promise<void> {
  const address = window.location.origin + pageIn(props.level, 'initiatives', one.value?.id ?? props.id)
  if (await attempt(() => navigator.clipboard.writeText(address))) tell('Copied the link to it.')
}
const facts = computed(() => {
  const of = one.value
  if (!of) return []
  return ([
    ['Level', personal.value ? 'Personal' : labelOf(props.level)], ['Made', timed(of.created_at)], ['Id', of.id],
  ] as const).map(([fact, value]) => [fact, visible(value)] as const)
})
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'initiatives')">Initiatives</RouterLink><span>›</span><span>{{ title || visible(id) }}</span>
    </div>
    <EmptyState v-if="gone" title="This initiative is not here any more">
      <span>{{ gone.code === 'NOT_AN_INITIATIVE' ? 'What has this id is no initiative.' : 'Its making was undone, or it is of another level.' }} <SaidWords :text="gone.hint ?? ''" /></span>
      <span class="row">
        <TypedForGone :place="editOf(id)" />
        <RouterLink class="button" :to="pageIn(level, 'initiatives')">See the initiatives of {{ name }}</RouterLink>
        <RouterLink v-if="gone.code === 'NOT_AN_INITIATIVE'" class="button" :to="pageIn(level, 'artifacts', id)">See what it is</RouterLink>
      </span>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="one">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ name }}.</b> Its goal, status and links change in Personal, and show here as they are there.</span>
        <RouterLink class="button" :to="pageIn('personal', 'initiatives', bare)">Open in Personal</RouterLink>
      </div>
      <div v-else-if="stopped" class="personal-note">{{ stopped }}</div>
      <div v-if="one.archived" class="archived-note">
        <span class="grow"><b>This one is archived.</b> It is out of the lists; what is linked to it stays as it is.</span>
        <KeyButton v-if="!stopped" ref="backButton" act="restore" :unavailable="making" @press="archive">Bring it back</KeyButton>
      </div>
      <div class="row top" data-del>
        <div class="stack grow heading">
          <div class="row">
            <LevelDot :personal="personal || level === 'personal'" said />
            <h1>{{ title }}</h1>
            <span class="pill is-quiet">initiative</span>
            <span class="pill" :class="`initiative-${one.status}`">{{ NAMES[one.status].toLowerCase() }}</span>
          </div>
          <p class="the-goal">{{ visible(one.goal) }}</p>
        </div>
        <KeyButton ref="editButton" act="edit" :unavailable="fixed" @press="editing = true">Edit…</KeyButton>
        <PinButton :level="level" :of="{ id: one.id, name: title }" :visit="visit" />
        <KeyButton act="copyLink" @press="copyLink">Copy link</KeyButton>
        <KeyButton v-if="!one.archived" ref="awayButton" act="remove" :unavailable="stopped ?? making" @press="archive">Archive</KeyButton>
      </div>
      <DraftLine v-if="!editing" :draft="draft" opens="Edit" :fixed="fixed" @gone="editButton?.focus()" />
      <div class="cards">
        <NextCard :level="level" :one="one" :today="today" :fixed="fixed" :toggle="toggle" :add="add" />
        <MovesCard :level="level" :one="one" />
      </div>
      <div class="cards">
        <div class="stack double-card">
          <ThingsCard :level="level" :one="one" :fixed="fixed" :making="making" :making-of="makingOf" :link="link" :unlink="unlink" />
        </div>
        <div class="stack">
          <section class="card" aria-label="Status and dates">
            <div class="stack part" role="group" aria-label="Status">
              <span class="choices-name bare">Status</span>
              <div class="row tight">
                <KeyButton v-for="status in STATUSES" :key="status" alike small look="chip" :current="one.status === status" :unavailable="fixed ?? making" @press="one.status === status || setStatus(status)">{{ NAMES[status] }}</KeyButton>
              </div>
            </div>
            <div class="stack part"><span class="choices-name bare">Dates</span><span>{{ days(one, today) }}</span></div>
          </section>
          <section class="card" aria-label="Details">
            <h2>Details</h2>
            <dl><template v-for="[fact, value] in facts" :key="fact"><dt>{{ fact }}</dt><dd :class="{ mono: fact === 'Id' }"><TimedWords :text="value" /></dd></template></dl>
            <TagsRow :id="one.id" :level="level" :tags="one.tags" :fixed="fixed" :changes="changes" />
          </section>
        </div>
      </div>
      <CallBox
        v-if="editing" :level="level" operation="work.initiative_update" title="Edit the initiative" :filled="filled" :sent="{ initiative: one.id, was: began }" :shown="['name', 'goal', 'start', 'end']"
        does="Save" edits stays :draft="draft" :said="saved" :then="now" @done="editing = false"
      >
        <p class="muted">What belongs to it stays linked.</p>
        <div v-if="meanwhile" class="row changed-since" role="alert">
          <span class="grow"><b>The goal was changed since you began.</b> It says now: {{ visible(one.goal) }}</span>
          <KeyButton alike @press="overIt">Go on with mine</KeyButton>
        </div>
      </CallBox>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the initiative…</p>
  </section>
</template>
