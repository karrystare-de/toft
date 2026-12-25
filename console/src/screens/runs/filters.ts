// What the runs shown must be (`useFilters`), as the page shows it and the server takes it.
import type { Query } from '../../api'
import type { Choice } from '../../components/ChoiceRow.vue'
import { choicesFrom, type Count } from '../../counts'
import { STATUSES, statusLabel } from '../../status'
import { midnight } from '../../time'

export type Filters = Record<'text' | (typeof PICKED)[number], string>
export const PICKED = [
  'started', 'children', 'status', 'runtime', 'module', 'in_environment', 'opened_by',
  'artifact',
] as const

export const STARTED: Choice[] = [
  { value: '', label: 'Any date' }, { value: 'today', label: 'Today' }, { value: '7d', label: 'Last 7 days' },
]
/** The filters beside the list: their name, the act that goes to each, and how a value is shown. */
export const FACETS = [
  { filter: 'status', name: 'Status', act: 'status' },
  { filter: 'runtime', name: 'Runs in', act: 'runsIn' },
  { filter: 'module', name: 'Module', act: 'module' },
  { filter: 'in_environment', name: 'Environment', act: 'environment' },
  { filter: 'opened_by', name: 'Started from', act: 'startedFrom' },
] as const
const NONE = '-'

/** The filters as `runs.list` and `runs.counts` take them. Text with `=` in it is a key that
 * run history keeps and its value (`table=sales.orders`); any other is looked for in the
 * operation, what the run is about, and its id. */
export function askedOf(filters: Filters): Query {
  const { text, started, children, ...others } = filters
  const asked = text.trim()
  return {
    ...others,
    ...(/^[\w.]+=/.test(asked) ? { where: asked } : { find: asked }),
    since: started === 'today' ? midnight() : started,
    all: children ? true : null,
  }
}

export function openedBy(kind: string | null | undefined): string {
  if (kind === 'cli') return 'the CLI'
  if (kind === 'console') return 'the console'
  if (kind === 'notebook' || kind === 'script') return `a ${kind}`
  return kind && kind !== NONE ? kind : 'not known'
}

/** What made a run, in a few words after it: the run it is a part of, or where it was started. */
export function madeBy({ parent_operation: parent, opened_by: opener }: { parent_operation: string | null; opened_by: string | null }): string {
  return parent ? `by ${parent}` : opener ? `from ${openedBy(opener)}` : ''
}

/** Where a run runs, or ran. */
export function ranIn({ runs_in, status }: { runs_in: string | null; status: string }): string {
  if (runs_in === null) return status === 'running' ? 'no runtime yet' : 'no runtime reached'
  return runs_in === 'main' ? 'main' : `runtime ${runs_in}`
}

function labelOf(filter: string, value: string): string {
  if (filter === 'opened_by') return openedBy(value)
  if (filter === 'status') return statusLabel(value)
  return value === NONE ? 'none' : value
}

/** The values of a filter to pick from, with how many runs each leaves. */
export const choicesOf = (filter: string, picked: string, counts: Count[]): Choice[] =>
  choicesFrom(
    picked,
    counts.length
      ? counts.flatMap(({ filter: of, value, runs }) => (of === filter && value !== null ? [{ value, count: runs }] : []))
      : null,
    { label: (value) => labelOf(filter, value), order: filter === 'status' ? STATUSES : [], last: NONE },
  )
