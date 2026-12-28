// What `runs.counts` says: how many runs each filter would leave, by its values; and the choices
// a filter gives, with how many each leaves.
import type { Choice } from './components/ChoiceRow.vue'

export interface Count {
  filter: string
  value: string | null
  runs: number
}
export interface Counts {
  counts: Count[]
  /** That older runs were deleted, and when: a sentence of the server's. */
  deleted?: string | null
}

export const countOf = (counts: Count[], filter: string, value: string | null = null): number =>
  counts.find((c) => c.filter === filter && c.value === value)?.runs ?? 0

interface Shown {
  label?: (value: string) => string
  order?: readonly string[]
  last?: string
  /** How many All leaves: the sum when it is left out, null when it is not known. */
  total?: number | null
  /** Whether each leaves so many at least: they were counted in the first of a longer list. */
  atLeast?: boolean
}

/** The values of a filter to pick from, with how many each leaves; the picked one is always
 * there. They stay in one order while the counts change: `order`'s, then by name,
 * and `last` after all. `counted` is null before there is any count: none shows then. */
export function choicesFrom(
  picked: string, counted: readonly { value: string; count: number }[] | null,
  { label = (value) => value, order = [], last, total, atLeast }: Shown = {},
): Choice[] {
  if (!counted) {
    return choicesFrom(picked, [], { label }).map((choice) => ({ ...choice, count: undefined }))
  }
  const all = total === undefined ? counted.reduce((sum, { count }) => sum + count, 0) : (total ?? undefined)
  const values = new Set([...counted.map(({ value }) => value), ...(picked ? [picked] : [])])
  const place = (value: string) =>
    value === last ? order.length + 1 : order.includes(value) ? order.indexOf(value) : order.length
  return [
    { value: '', label: 'All', count: all, atLeast },
    ...[...values].sort((a, b) => place(a) - place(b) || a.localeCompare(b)).map((value) => ({
      value, label: label(value), count: counted.find((one) => one.value === value)?.count ?? 0, atLeast,
    })),
  ]
}
