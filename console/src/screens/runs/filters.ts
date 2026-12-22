// What the runs shown must be: kept in the page's address, so that back, forward and a reload
// bring them back, and sent to the server, which reads and refuses them.
import type { LocationQuery } from 'vue-router'
import type { Query } from '../../api'
import type { Choice } from '../../components/ChoiceRow.vue'
import { STATUSES, statusLabel } from '../../status'
import { midnight, type Count } from './counts'

export type Filters = Record<(typeof NAMES)[number], string>
const NAMES = [
  'text', 'started', 'children', 'status', 'runtime', 'module', 'in_environment', 'opened_by',
] as const

export const STARTED: Choice[] = [
  { value: '', label: 'Any date' }, { value: 'today', label: 'Today' }, { value: '7d', label: 'Last 7 days' },
]
/** The filters beside the list: their name, their key, and how a value is shown. */
export const FACETS = [
  { filter: 'status', name: 'Status', keys: 'Alt+S' },
  { filter: 'runtime', name: 'Runs in', keys: 'Alt+I' },
  { filter: 'module', name: 'Module', keys: 'Alt+M' },
  { filter: 'in_environment', name: 'Environment', keys: 'Alt+N' },
  { filter: 'opened_by', name: 'Started from', keys: 'Alt+O' },
] as const
const NONE = '-'

export function filtersOf(query: LocationQuery): Filters {
  const one = (name: string) => {
    const given = query[name]
    return (Array.isArray(given) ? given[0] : given) ?? ''
  }
  return Object.fromEntries(NAMES.map((name) => [name, one(name)])) as Filters
}

/** The filters as the address keeps them: only those that are set. */
export const addressOf = (filters: Filters): Record<string, string> =>
  Object.fromEntries(Object.entries(filters).filter(([, value]) => value))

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

/** The values of a filter to pick from, with how many runs each leaves; the picked one is
 * always there. They stay in one order while the counts change. */
export function choicesOf(filter: string, picked: string, counts: Count[]): Choice[] {
  const counted = counts.filter((c) => c.filter === filter && c.value !== null)
  const values = new Set([...counted.map((c) => c.value as string), ...(picked ? [picked] : [])])
  const place = (value: string) => {
    const at = filter === 'status' ? STATUSES.indexOf(value) : 0
    return at < 0 ? STATUSES.length : at
  }
  const sorted = [...values].sort(
    (a, b) => place(a) - place(b) || Number(a === NONE) - Number(b === NONE) || a.localeCompare(b),
  )
  return [
    { value: '', label: 'All', count: counted.reduce((sum, c) => sum + c.runs, 0) },
    ...sorted.map((value) => ({
      value,
      label: labelOf(filter, value),
      count: counted.find((c) => c.value === value)?.runs ?? 0,
    })),
  ]
}
