<script setup lang="ts">
// Screen 8: a level's initiatives, and personal's read-only beside them, by status: when each moved
// last and what comes next in it. The page holds them all, so its filters ask the server nothing.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import ChoiceRow from '../../components/ChoiceRow.vue'
import DraftLine from '../../components/DraftLine.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelSquare from '../../components/LevelSquare.vue'
import PageTitle from '../../components/PageTitle.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useDraft } from '../../drafts'
import { useFilters } from '../../filters'
import { labelOf, notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { many, number, visible } from '../../text'
import { midnight } from '../../time'
import { useKept } from '../../visits'
import CallBox from '../search/CallBox.vue'
import type { Started } from '../search/form'
import { isPersonals } from '../tasks/tasks'
import { madeNow } from './fresh'
import InitiativeRow from './InitiativeRow.vue'
import { type Found, type Line, NAMES, NOTES, quoted, type Status, STATUSES } from './initiatives'

const props = defineProps<{ level: string }>()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')

const { filters, pick, clear, one } = useFilters(['status', 'personal', 'archived'])
const status = one('status')
const withPersonal = computed(() => filters.value.personal !== 'no')
const withOld = computed(() => filters.value.archived === 'yes')

const found = shallowRef<Found | null>(null)
useKept('initiatives', found)
const today = ref(midnight())
// The server reads all that belongs to each of them: 200 with 300 things each take it seconds. So
// the longer an answer took, the later it is asked again: at most a twentieth of its time.
const [OFTEN, SELDOM] = [20_000, 120_000]
let took = 0
const { now } = usePoll<Found>({
  ask: async (signal) => {
    const began = performance.now()
    const answer = await get<Found>(inLevel(props.level, 'initiatives'), { archived: withOld.value || null }, signal)
    took = performance.now() - began
    return answer
  },
  got: (answer) => {
    today.value = midnight()
    found.value = answer
  },
  every: () => Math.min(SELDOM, Math.max(OFTEN, 20 * took)),
  key: () => withOld.value,
})

const shown = computed(() => (found.value?.initiatives ?? []).filter((each) => withPersonal.value || !isPersonals(each)))
const live = computed(() => shown.value.filter((each) => !each.archived))
const of = (all: Line[], which: string) => all.filter((each) => !which || each.status === which)
const choices = computed(() => [['', 'All'], ...STATUSES.map((each) => [each, NAMES[each]])].map(([value = '', label = '']) =>
  ({ value, label, count: of(live.value, value).length })))
const groups = computed(() => {
  const by = STATUSES.map((each) => ({ name: NAMES[each], note: stopped.value ? '' : NOTES[each], rows: of(live.value, each) }))
  const seen = by.filter((_, at) => !status.value || STATUSES[at] === status.value)
  const old = { name: 'Archived', note: 'out of the lists; what belongs to them stays linked', rows: of(shown.value, status.value).filter((each) => each.archived) }
  return [...seen, ...(withOld.value ? [old] : [])].filter((group) => group.rows.length)
})
/** Why nothing shows, when a filter is it. */
const none = computed(() => (NAMES[status.value as Status] ? `None is ${NAMES[status.value as Status].toLowerCase()}` : 'None matches'))
const empty = computed(() => !!found.value && !live.value.length && !status.value)

const line = computed(() => {
  const active = (theirs: boolean) => (found.value?.initiatives ?? []).filter((each) => each.status === 'active' && !each.archived && isPersonals(each) === theirs).length
  const [own, theirs] = [active(false), active(true)]
  return `${own ? many(own, 'active initiative') : 'No active initiative'} in ${name.value}${theirs ? `, and ${theirs} of Personal’s, read-only here` : ''}.`
})

const stopped = computed(() => notActive(props.level))
const adding = ref(false)
const addButton = useTemplateRef('addButton')
const draft = useDraft(() => ({ level: props.level, save: 'work.initiative_create', name: 'a new initiative' }))
const made = (report: Record<string, unknown>) => `Made ${quoted(String(report.name))} (work.initiative_create).`
/** A new one opens on its page, for its first task: unless its reader went elsewhere meanwhile. */
async function opened(ended?: Started): Promise<void> {
  const id = ended?.report?.id
  const here = router.currentRoute.value.path === pageIn(props.level, 'initiatives')
  if (typeof id !== 'string' || !here) return now()
  madeNow(id)
  await router.push(pageIn(props.level, 'initiatives', id))
}
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Initiatives</PageTitle>
        <div class="muted">{{ found ? line : `Asking for the initiatives of ${name}…` }}</div>
      </div>
      <KeyButton ref="addButton" act="add" look="main" :unavailable="stopped" @press="adding = true">New initiative…</KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <DraftLine v-if="!adding" :draft="draft" opens="New initiative" :fixed="stopped" @gone="addButton?.focus()" />
    <template v-if="found">
      <div v-if="found.initiatives.length || found.counts.archived" class="row">
        <ChoiceRow v-model="status" name="Status" act="status" :choices="choices" chips />
        <label v-if="inTenant" class="check"><input type="checkbox" :checked="withPersonal" @change="pick({ personal: withPersonal ? 'no' : '' })"><LevelSquare :of="{ name: 'personal', colour: null }" plain />Personal’s</label>
        <label v-if="found.counts.archived || withOld" class="check"><input type="checkbox" :checked="withOld" @change="pick({ archived: withOld ? '' : 'yes' })">Archived ones, {{ number(found.counts.archived) }}</label>
      </div>
      <EmptyState v-if="empty" :title="`No initiative in ${name} yet`">
        <span>
          One is a piece of work with a goal, that its tasks and documents are gathered under. Make one here, or with
          <TypedCommand :command="`--tenant ${level} work initiative-create &quot;Migrate billing&quot; --goal &quot;Every invoice comes from the new system&quot;`" />.
        </span>
      </EmptyState>
      <EmptyState v-else-if="!groups.length" :title="none">
        <KeyButton act="clearFilters" @press="clear">Show all of them</KeyButton>
      </EmptyState>
      <section v-for="group in groups" :key="group.name" class="stack" :aria-label="group.name">
        <div class="row tight"><h2>{{ group.name }}</h2><span class="muted">{{ group.note }}</span></div>
        <div class="card rows initiatives">
          <InitiativeRow v-for="each in group.rows" :key="each.id" :data-row="each.id" :level="level" :one="each" :today="today" :stopped="stopped" />
        </div>
      </section>
      <p v-if="found.total > found.initiatives.length" class="muted small" data-rest>
        These are the first {{ number(found.initiatives.length) }} of {{ number(found.total) }}. Find any other with
        <TypedCommand :command="`--tenant ${level} work initiatives --name PART`" />.
      </p>
      <p v-if="!empty" class="muted small">An initiative is a piece of work with a goal. It moves when something that belongs to it does: a task, a document, a run.</p>
    </template>
    <CallBox
      v-if="adding" :level="level" operation="work.initiative_create" title="New initiative" :filled="{}" :shown="['start', 'end']" does="Make it" stays
      :draft="draft" :said="made" :then="opened" @done="adding = false"
    >
      <p class="muted">A name and a goal are needed. Link the rest from its page.</p>
    </CallBox>
  </section>
</template>
