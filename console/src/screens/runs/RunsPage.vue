<script setup lang="ts">
// Screen 28: a level's runs, live and past, newest first, with filters.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StatusPill from '../../components/StatusPill.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import WarningList from '../../components/WarningList.vue'
import { useKey } from '../../keys'
import { labelOf } from '../../levels'
import { useList } from '../../list'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { type Count, countOf, type Counts } from './counts'
import { addressOf, askedOf, choicesOf, FACETS, type Filters, filtersOf, ranIn, STARTED } from './filters'
import RunsTabs from './RunsTabs.vue'
import type { RunPage, RunRow } from './shapes'
import StartedFrom from './StartedFrom.vue'

const props = defineProps<{ level: string }>()
const route = useRoute()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))

const filters = computed(() => filtersOf(route.query))
const filtered = computed(() => Object.keys(addressOf(filters.value)).length > 0)
const pick = (picked: Partial<Filters>, how: 'push' | 'replace' = 'push') =>
  router[how]({ query: addressOf({ ...filters.value, ...picked }) })
const facet = (filter: keyof Filters) =>
  computed({ get: () => filters.value[filter], set: (value) => void pick({ [filter]: value }) })
const chosen = Object.fromEntries(FACETS.map((f) => [f.filter, facet(f.filter)]))
const started = facet('started')
const children = computed({ get: () => !!filters.value.children, set: (on) => void pick({ children: on ? '1' : '' }) })
const childrenBox = useTemplateRef('childrenBox')
useKey(() => 'Alt+K', () => childrenBox.value?.click())

// typed text waits for a pause, and is one step back
const text = ref(filters.value.text)
const textBox = useTemplateRef('textBox')
useKey(() => 'Alt+Q', () => textBox.value?.focus())
let typing: number | undefined
watch(() => filters.value.text, (now) => { if (now !== text.value.trim()) text.value = now })
onBeforeUnmount(() => clearTimeout(typing))
function typed(): void {
  clearTimeout(typing)
  typing = window.setTimeout(() => void pick({ text: text.value.trim() }, filters.value.text ? 'replace' : 'push'), 300)
}

const { rows, more, warnings, failure, loading, loadOlder, olderLoading, olderFailure } = useList<RunRow, Filters>({
  question: () => filters.value,
  ask: async (of, before, signal) => {
    const { runs, ...page } = await get<RunPage>(inLevel(props.level, 'runs'), { ...askedOf(of), before }, signal)
    return { ...page, rows: runs }
  },
  id: (run) => run.run_id,
  every: (shown) => (shown.some((run) => run.status === 'running') ? 2000 : 5000),
})

const counts = shallowRef<Count[]>([])
useKept('counts', counts)
usePoll<Counts>({
  ask: (signal) => get(inLevel(props.level, 'runs', 'counts'), askedOf(filters.value), signal),
  got: (answer) => { counts.value = answer.counts },
  every: () => 5000,
  key: () => filters.value,
})
const total = computed(() => (counts.value.length ? countOf(counts.value, 'total') : null))
const runAddress = (id: string) => `/l/${encodeURIComponent(props.level)}/runs/${encodeURIComponent(id)}`
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Runs and jobs</h1>
        <div class="muted">Every run of {{ name }}, live and past.</div>
      </div>
      <KeyButton keys="Alt+R" unavailable="Not built yet: run the last failed run again">Re-run last failed</KeyButton>
    </div>
    <RunsTabs :level="level" :runs="filtered ? undefined : total" />
    <div class="with-aside">
      <aside aria-label="Filters">
        <ChoiceRow
          v-for="{ filter, name: called, keys } in FACETS" :key="filter" v-model="chosen[filter]!.value"
          :name="called" :keys="keys" :choices="choicesOf(filter, filters[filter], counts)"
        />
      </aside>
      <div class="stack grow">
        <div class="row">
          <label class="field grow">
            <ShapeIcon shape="search" />
            <input
              ref="textBox" v-model="text" type="search" aria-label="Filter runs" maxlength="500"
              placeholder="Filter by operation, artifact or run id"
              title="Or by a param that run history keeps: table=sales.orders" @input="typed"
            >
            <KeyHint keys="Alt+Q" />
          </label>
          <ChoiceRow v-model="started" name="Started" keys="Alt+W" :choices="STARTED" chips />
          <label class="check"><input ref="childrenBox" v-model="children" type="checkbox">Show child runs <KeyHint keys="Alt+K" /></label>
          <KeyButton v-if="filtered" keys="Alt+X" @press="router.push({ query: {} })">Clear filters</KeyButton>
        </div>
        <WarningList :warnings="warnings" />
        <div v-if="rows.length" class="scroll">
          <table class="runs">
            <thead>
              <tr>
                <th scope="col">Status</th><th scope="col">Operation</th><th scope="col">Started</th>
                <th scope="col">Took</th><th scope="col">Runs in</th><th scope="col">Environment</th>
                <th scope="col">Started from</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in rows" :key="run.run_id">
                <td><StatusPill :status="run.status" /></td>
                <td>
                  <span v-if="run.parent" class="muted" aria-hidden="true">└ </span>
                  <RouterLink class="mono strong" :to="runAddress(run.run_id)">{{ visible(run.operation) }}</RouterLink>
                  <div v-if="run.about || run.parent" class="muted under">
                    {{ visible(run.about ?? '') }}
                    <template v-if="run.parent"> in {{ visible(run.parent_operation ?? 'another run') }}</template>
                  </div>
                </td>
                <td :title="wholeMoment(run.started_at)">{{ startedAt(run.started_at) }}</td>
                <td>{{ visible(run.duration ?? '–') }}</td>
                <td>{{ visible(ranIn(run)) }}</td>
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
        <div v-if="more && rows.length">
          <KeyButton keys="Alt+L" :unavailable="olderLoading ? 'They are on their way' : null" @press="loadOlder">Older runs</KeyButton>
        </div>
        <p class="muted small">
          A run is one call through the Dispatcher; a job is a run in a runtime. Params are kept
          sanitized: secret fields and bind values are never recorded. Logs are kept 30 days; the run
          record stays.
        </p>
      </div>
    </div>
  </section>
</template>
