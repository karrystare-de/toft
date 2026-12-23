// A diff the server made, as the lines a page shows.
import { expect, it } from 'vitest'
import { changeSaid, diffLines, MOST_LINES } from '../src/diff'
import { REAL } from './answers'

it('gives each line its number before and after', () => {
  const diff = '--- a\n+++ b\n@@ -1,3 +1,3 @@\n one\n-two\n+2\n+@@ -9 +9 @@\n three\n@@ -20 +21,0 @@\n---- x\r\n\\ No newline at end of file\n'
  expect(diffLines(diff).lines).toEqual([
    { sign: '@', text: 'Line 1', was: null, now: null },
    { sign: ' ', was: 1, now: 1, text: 'one' }, { sign: '-', was: 2, now: null, text: 'two' }, { sign: '+', was: null, now: 2, text: '2' },
    { sign: '+', was: null, now: 3, text: '@@ -9 +9 @@' }, { sign: ' ', was: 3, now: 4, text: 'three' },
    { sign: '@', text: 'Line 21', was: null, now: null },
    { sign: '-', was: 20, now: null, text: '--- x', end: 'no newline' },
  ])
  expect(diffLines('')).toEqual({ lines: [], more: 0 })
})
it('cuts long lines, and gives no more lines than a reader looks at', () => {
  const long = 'x'.repeat(5000)
  const many = Array.from({ length: MOST_LINES + 5 }, (_, i) => `+${i}`).join('\n')
  const { lines, more } = diffLines(`--- a\n+++ b\n@@ -1 +1,9 @@\n-${long}\n${many}\n`)
  expect(lines[1]?.text).toMatch(/^x{2000}… \(5000 letters\)$/)
  expect([lines.length, more]).toEqual([MOST_LINES, 7])
  expect(diffLines('--- a\n+++ b\n@@ -0,0 +1 @@\n+--- x\n').lines).toEqual([
    { sign: '@', text: 'Line 1', was: null, now: null }, { sign: '+', text: '--- x', was: null, now: 1 },
  ])
})
it('has as many lines as the server says', () => {
  const { diff, added, removed } = REAL.queries.diff
  const { lines } = diffLines(diff)
  expect([lines.filter(({ sign }) => sign === '+').length, lines.filter(({ sign }) => sign === '-').length]).toEqual([added, removed])
})
it('a change is said in words', () => {
  expect([[1, 0], [3, 1], [0, 2], [0, 0], [null, null]].map(([a, b]) => changeSaid(a ?? null, b ?? null))).toEqual([
    '1 line added', '3 lines added, 1 removed', '2 lines removed', '', '',
  ])
})
