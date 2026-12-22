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
