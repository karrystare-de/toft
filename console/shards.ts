// Which test files each part of CI runs (`vitest run --shard=2/3`; ci.yml says how many parts there are),
// and in which order. Vitest deals them by a hash of their names, which put the two longest files
// together: one of three parts would take twice as long as the others. Here the longest goes first, each
// to the part with the least so far.
import { statSync } from 'node:fs'
import { basename } from 'node:path'
import { BaseSequencer, type TestSpecification } from 'vitest/node'

/** The seconds of the files that take much longer than their size tells: most open every page. CI's log
 * has each file's time (`✓ tests/pressed.test.ts (165 tests) 74000ms`): when one part takes much longer
 * than the others, write here what it says of its longest. */
export const LONG: Record<string, number> = {
  'pressed.test.ts': 74, 'inside.test.ts': 67, 'going.test.ts': 25, 'lists.test.ts': 24, 'everykey.test.ts': 21,
  'sheet.test.ts': 19, 'queries.test.ts': 19, 'tasks.test.ts': 14, 'projects.test.ts': 11, 'lakes.test.ts': 11, 'pipelines.test.ts': 10,
}
const PACE = 5500 // bytes of any other file for a second of it
/** What the first part does besides its tests: lint, types and the build take 30 s, and all three workers wait. */
export const CHECKS = 90

export const secondsOf = (name: string, bytes: number): number => LONG[name] ?? bytes / PACE

/** Files by their seconds, the longest first; of two alike, by name. */
export const longestFirst = (seconds: ReadonlyMap<string, number>): string[] =>
  [...seconds].sort(([a, long], [b, other]) => other - long || (a < b ? -1 : 1)).map(([file]) => file)

/** The files of each of `count` parts. */
export function dealt(seconds: ReadonlyMap<string, number>, count: number): string[][] {
  const parts = Array.from({ length: count }, (_, at) => ({ files: [] as string[], seconds: at === 0 && count > 1 ? CHECKS : 0 }))
  for (const file of longestFirst(seconds)) {
    const least = parts.reduce((one, other) => (other.seconds < one.seconds ? other : one))
    least.files.push(file)
    least.seconds += seconds.get(file) ?? 0
  }
  return parts.map(({ files }) => files)
}

const timed = (files: readonly TestSpecification[]) => new Map(files.map(({ moduleId }) => [moduleId, secondsOf(basename(moduleId), statSync(moduleId).size)]))

export class ByTime extends BaseSequencer {
  override async shard(files: TestSpecification[]): Promise<TestSpecification[]> {
    const { index, count } = this.ctx.config.shard ?? { index: 1, count: 1 }
    const mine = dealt(timed(files), count)[index - 1] ?? []
    return files.filter(({ moduleId }) => mine.includes(moduleId))
  }

  /** A whole run, as on somebody's own machine, goes by what vitest remembers of the last one. */
  override async sort(files: TestSpecification[]): Promise<TestSpecification[]> {
    if (!this.ctx.config.shard) return super.sort(files)
    const order = longestFirst(timed(files))
    return [...files].sort((a, b) => order.indexOf(a.moduleId) - order.indexOf(b.moduleId))
  }
}
