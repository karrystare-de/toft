// What `runs.counts` says: how many runs each filter would leave, by its values.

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

/** The start of today here, as `since` takes it. */
export function midnight(now = new Date()): string {
  const two = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`
}
