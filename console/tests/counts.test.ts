// A count is written one way on every page: `1,675`, by `number` and `many` of `src/text.ts`. Every page of the
// console is opened here with each count of its answers in the thousands.
import { afterEach, expect, it, vi } from 'vitest'
import { addresses, all } from './addresses'
import { type Answers, type Asked, close } from './page'

afterEach(() => { close(); vi.restoreAllMocks() })

const MANY = 5012
/** What an answer counts, by the names that it has for it. */
const COUNTS = /^(total|found|count|more|more_others|late|stale|waiting|open|paused|active|closed|dropped|done|own|earlier|to_chase|to_decide|artifacts|documents|designs|queries|files|runs|tasks|tasks_open|tasks_late|tasks_waiting|things|profiles|projects|pipelines|lookups|runtimes|entries|lake_tables|scopes|captures|uses|cards|places|times|findings|tables|rows|columns|jobs|failures|subtasks|subtasks_done|links)$/
function inThousands(said: unknown, name = ''): unknown {
  if (typeof said === 'number') return COUNTS.test(name) && Number.isInteger(said) && said > 0 ? MANY : said
  if (Array.isArray(said)) return said.map((one) => inThousands(one))
  if (said && typeof said === 'object' && 'there' in said) return said // Start here has six lines, and no more
  if (said && typeof said === 'object' && Object.getPrototypeOf(said) === Object.prototype) return Object.fromEntries(Object.entries(said).map(([key, value]) => [key, inThousands(value, key)]))
  return said
}
const many = (answers: Answers) => Object.fromEntries(Object.entries(answers).map(([at, answer]) =>
  [at, typeof answer === 'function' ? (asked: Asked) => inThousands(answer(asked)) : inThousands(answer)])) as Answers

const BARE = /.{0,30}(?<![\d.:/#-])5012(?![\d:/-]).{0,30}/g
const shown: string[] = []
it.each(addresses)('$address has no bare number where a count stands', async ({ address, typed, answers }) => {
  const page = await all(address, many(answers), typed)
  const says = page.all('main, aside, dialog').map((one) => one.textContent ?? '').join('\n')
  expect(says.match(BARE) ?? []).toEqual([])
  if (says.includes('5,012')) shown.push(address)
})
it('has looked at pages that count', () => { expect(shown.length).toBeGreaterThan(20) })
