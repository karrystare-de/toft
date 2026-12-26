// Which files each part of CI runs: every one of them in one part, whatever their number, and no part
// much longer than another.
import { existsSync, readdirSync, statSync } from 'node:fs'
import { basename, join } from 'node:path'
import { expect, it } from 'vitest'
import type { TestSpecification, Vitest } from 'vitest/node'
import { ByTime, CHECKS, dealt, LONG, longestFirst, secondsOf } from '../shards'

const FILES = readdirSync(__dirname).filter((name) => name.endsWith('.test.ts'))
const REAL = new Map(FILES.map((name) => [name, secondsOf(name, statSync(join(__dirname, name)).size)]))
const sum = (seconds: number[]) => seconds.reduce((all, one) => all + one, 0)

it.each([1, 2, 3, 4, 7])('each file is in one of %i parts, and no part has none', (count) => {
  const parts = dealt(REAL, count)
  expect(parts).toHaveLength(count)
  expect(parts.flat().sort()).toEqual([...FILES].sort())
  expect(parts.every((files) => files.length)).toBe(true)
})
it('what vitest is given for the parts is every file once, the longest of a part first', async () => {
  const files = FILES.map((name) => ({ moduleId: join(__dirname, name) }) as TestSpecification)
  const parts = await Promise.all([1, 2, 3].map(async (index) => {
    const by = new ByTime({ config: { shard: { index, count: 3 } } } as Vitest)
    return (await by.sort(await by.shard(files))).map(({ moduleId }) => basename(moduleId))
  }))
  expect(parts.flat().sort()).toEqual([...FILES].sort())
  expect(parts.map((names) => longestFirst(new Map(names.map((name) => [name, REAL.get(name) ?? 0]))))).toEqual(parts)
})
it('every part is dealt by each runner alike, in whatever order it finds the files', () => {
  expect(dealt(new Map([...REAL].reverse()), 3)).toEqual(dealt(REAL, 3))
})
it('the longest go to different parts, and the first part gets less: it has the checks too', () => {
  const costs = new Map([['a', 90], ['b', 80], ...Array.from({ length: 60 }, (_, at): [string, number] => [`c${at}`, 5])])
  const parts = dealt(costs, 3).map((files) => ({ files, seconds: sum(files.map((one) => costs.get(one) ?? 0)) }))
  expect(parts.findIndex(({ files }) => files.includes('a'))).not.toBe(parts.findIndex(({ files }) => files.includes('b')))
  const [first = 0, ...others] = parts.map(({ seconds }) => seconds)
  for (const one of others) expect(Math.abs(first + CHECKS - one)).toBeLessThanOrEqual(5)
})
it('a part begins with its longest file, so that none is left when the others are done', () => {
  expect(longestFirst(new Map([['a', 1], ['b', 9], ['c', 4]]))).toEqual(['b', 'c', 'a'])
})
it('a file is as long as is written of it, and any other as its size says', () => {
  expect([secondsOf('pressed.test.ts', 10), secondsOf('new.test.ts', 0) < secondsOf('new.test.ts', 9000)]).toEqual([LONG['pressed.test.ts'], true])
  expect(Object.keys(LONG).filter((name) => !existsSync(join(__dirname, name))), 'files of `LONG` (shards.ts) that are gone').toEqual([])
})
