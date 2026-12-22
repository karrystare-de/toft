// The runs a list has loaded, a page at a time, as the pages come again.

export interface Page<Row> {
  runs: Row[]
  more: boolean
}

/** `rows` with `page` in its place: the page is what there is now from its newest run (or
 * from just before the run `before`) down to its oldest, or to the end without `more`. A run
 * loaded earlier in that stretch and not on the page no longer matches the filters. A run's id
 * begins with its time, so ids sort as the runs started. */
export function merged<Row extends { run_id: string }>(
  rows: readonly Row[], page: Page<Row>, before?: string,
): Row[] {
  const oldest = page.more ? (page.runs.at(-1)?.run_id ?? '') : ''
  const newer = before ? rows.filter((r) => r.run_id >= before) : []
  const older = rows.filter((r) => r.run_id < oldest)
  return [...newer, ...page.runs, ...older]
}
