<script setup lang="ts">
// Screen 28: a level's runs, live and past, newest first, with filters.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { failureOf, get, inLevel } from '../../api'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import FiltersPlace from '../../components/FiltersPlace.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import PageFilters from '../../components/PageFilters.vue'
import PageTitle from '../../components/PageTitle.vue'
import SaidWords from '../../components/SaidWords.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { type Count, countOf, type Counts } from '../../counts'
import { useFilters } from '../../filters'
import { useFilterKey, useKey } from '../../keys'
import { labelOf, pageIn } from '../../levels'
import { useList } from '../../list'
import { NAMES_NOTHING, tell, tellFailure } from '../../notices'
import { usePageRoom } from '../../pageroom'
import { usePoll } from '../../poll'
import { number, visible } from '../../text'
import { useKept } from '../../visits'
import { useRerun } from './again'
import { askedOf, choicesOf, FACETS, type Filters, PICKED, ranIn, STARTED } from './filters'
import RerunRun from './RerunRun.vue'
import RunsTabs from './RunsTabs.vue'
import type { RunPage, RunRow } from './shapes'
import StartedFrom from './StartedFrom.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))

const { filters, filtered, clear, one, typing } = useFilters(PICKED, ['text'])
const { narrow } = usePageRoom()
const chosen = Object.fromEntries(FACETS.map((f) => [f.filter, one(f.filter)]))
const started = one('started')
const withChildren = one('children')
const children = computed({ get: () => !!withChildren.value, set: (on) => { withChildren.value = on ? '1' : '' } })
const childrenBox = useTemplateRef('childrenBox')
useKey(() => 'childRuns', () => childrenBox.value?.click(), { does: () => 'Show child runs' })
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)

const { rows, more, failure, loading, loadOlder, olderLoading, olderFailure } = useList<RunRow, Filters>({
  question: () => filters.value,
  ask: async (of, before, signal) => {
    const { runs, ...page } = await get<RunPage>(inLevel(props.level, 'runs'), { ...askedOf(of), before }, signal)
    return { ...page, rows: runs }
  },
  id: (run) => run.run_id,
  every: (shown) => (shown.some((run) => run.status === 'running') ? 2000 : 5000),
})

const { of, busy, start, done } = useRerun()
const looking = ref(false)
/** The newest failed run of the level, whatever the filters show. */
async function rerunLastFailed(): Promise<void> {
  if (looking.value) return
  looking.value = true
  try {
    const { runs } = await get<RunPage>(inLevel(props.level, 'runs'), { status: 'failed' })
    if (runs[0]) start(runs[0].run_id)
    else tell(`No failed run in ${labelOf(props.level)} to re-run.`, { on: NAMES_NOTHING })
  } catch (error) {
    tellFailure(failureOf(error))
  } finally {
    looking.value = false
  }
}

const counts = shallowRef<Count[]>([])
useKept('counts', counts)
/** That runs of the time asked for were deleted: a list that ends may have had more. */
const deleted = ref<string | null>(null)
usePoll<Counts>({
  ask: (signal) => get(inLevel(props.level, 'runs', 'counts'), askedOf(filters.value), signal),
  got: (answer) => { [counts.value, deleted.value] = [answer.counts, answer.deleted ?? null] },
  every: () => 5000,
  key: () => filters.value,
})
const total = computed(() => (counts.value.length ? countOf(counts.value, 'total') : null))
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Runs and jobs</PageTitle>
        <div class="muted">Every run of {{ name }}, live and past.</div>
      </div>
      <KeyButton act="run" :unavailable="looking ? 'Looking for it' : busy" @press="rerunLastFailed">Re-run last failed</KeyButton>
    </div>
    <RerunRun v-if="of" :level="level" :run-id="of" @done="done" />
    <RunsTabs :level="level" :runs="filtered ? undefined : total" />
    <div class="with-aside">
      <PageFilters :on="[...FACETS.map(({ filter }) => filters[filter]), filters.started]">
        <ChoiceRow
          v-for="{ filter, name: called, act } in FACETS" :key="filter" v-model="chosen[filter]!.value"
          :name="called" :act="act" :choices="choicesOf(filter, filters[filter], counts)"
        />
        <ChoiceRow v-if="narrow" v-model="started" name="Started" act="when" :choices="STARTED" />
      </PageFilters>
      <div class="stack grow">
        <div class="row">
          <label class="field grow">
            <ShapeIcon shape="search" />
            <input
              ref="textBox" v-model="text" type="search" aria-label="Filter runs" maxlength="500" autocomplete="one-time-code" form="nowhere"
              placeholder="Filter by operation, error, artifact or run id"
              title="Words in any order. Or a param that run history keeps: table=sales.orders"
            >
            <KeyHint act="filter" />
          </label>
          <FiltersPlace />
          <ChoiceRow v-if="!narrow" v-model="started" name="Started" act="when" :choices="STARTED" chips />
          <label class="check"><input ref="childrenBox" v-model="children" type="checkbox">Show child runs <KeyHint act="childRuns" /></label>
          <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear filters</KeyButton>
        </div>
        <div v-if="filters.artifact" class="row tight">
          <span class="chip">touched <RouterLink :to="pageIn(level, 'artifacts', filters.artifact)">{{ visible(filters.artifact) }}</RouterLink></span>
          <KeyButton alike small @press="one('artifact').value = ''">Any artifact</KeyButton>
        </div>
        <div v-if="rows.length" class="scroll">
          <table class="runs" aria-label="Runs">
            <thead>
              <tr>
                <th scope="col">Status</th><th scope="col">Operation</th><th scope="col">Started</th>
                <th scope="col">Took</th><th scope="col">Runs in</th><th scope="col">Environment</th>
                <th scope="col">Started from</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in rows" :key="run.run_id" :data-row="run.run_id">
                <td><StatusPill :status="run.status" /></td>
                <td>
                  <span v-if="run.parent" class="muted" aria-hidden="true">└ </span>
                  <RouterLink class="mono strong" :to="pageIn(level, 'runs', run.run_id)">{{ visible(run.operation) }}</RouterLink>
                  <div v-if="run.about || run.parent" class="muted under">
                    {{ visible(run.about ?? '') }}
                    <template v-if="run.parent"> in {{ visible(run.parent_operation ?? 'another run') }}</template>
                  </div>
                  <div v-if="run.error_code" class="under run-error">
                    <span class="code" :class="{ warned: run.status !== 'failed' }">{{ visible(run.error_code) }}</span> <SaidWords :text="run.error ?? ''" />
                  </div>
                </td>
                <td><TimeOf :at="run.started_at" /></td>
                <td>{{ visible(run.duration ?? '–') }}</td>
                <td>{{ visible(ranIn(run)) }}<span v-if="run.environment" class="and-env">, {{ visible(run.environment) }}</span></td>
                <td>{{ visible(run.environment ?? '–') }}</td>
                <td><StartedFrom :of="run" /></td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState v-else-if="!loading && !failure && filtered" title="No run matches these filters">
          <span>Clear them, or show child runs too: a run that another run made is hidden until then.</span>
        </EmptyState>
        <EmptyState v-else-if="!loading && !failure" :title="`No runs in ${name} yet`">
          <span>Every call through toft is recorded here, from a notebook, a script or the command line. Try
            <TypedCommand :command="`--tenant ${level} storage list`" />.</span>
        </EmptyState>
        <p v-else-if="loading && !failure" class="muted">Asking for the runs of {{ name }}…</p>
        <ErrorBox v-if="olderFailure" :issue="olderFailure" />
        <div v-if="more && rows.length" class="row">
          <KeyButton act="showMore" :unavailable="olderLoading ? 'They are on their way' : null" @press="loadOlder">Older runs</KeyButton>
          <span class="muted small" data-rest>{{ number(rows.length) }}{{ total === null ? '' : ` of ${number(total)}` }} shown</span>
        </div>
        <p v-if="deleted && !more && !loading && !failure" class="muted"><SaidWords :text="deleted" /></p>
        <p class="muted small">
          A run is one call through the Dispatcher; a job is a run in a runtime. Params are kept
          sanitized: secret fields and bind values are never recorded. Logs are kept 30 days; the run
          record stays until you clean up the history (<code>toft runs gc</code>).
        </p>
      </div>
    </div>
  </section>
</template>
