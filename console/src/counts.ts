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
}

export const countOf = (counts: Count[], filter: string, value: string | null = null): number =>
  counts.find((c) => c.filter === filter && c.value === value)?.runs ?? 0

/** The values of a filter to pick from, with how many each leaves; the picked one is always
 * there. They stay in one order while the counts change: `order`'s, then by name,
 * and `last` after all. */
export function choicesFrom(
  picked: string, counted: readonly { value: string; count: number }[],
  { label = (value) => value, order = [], last }:
  { label?: (value: string) => string; order?: readonly string[]; last?: string } = {},
): Choice[] {
  const values = new Set([...counted.map(({ value }) => value), ...(picked ? [picked] : [])])
  const place = (value: string) =>
    value === last ? order.length + 1 : order.includes(value) ? order.indexOf(value) : order.length
  return [
    { value: '', label: 'All', count: counted.reduce((sum, { count }) => sum + count, 0) },
    ...[...values].sort((a, b) => place(a) - place(b) || a.localeCompare(b)).map((value) => ({
      value, label: label(value), count: counted.find((one) => one.value === value)?.count ?? 0,
    })),
  ]
}
