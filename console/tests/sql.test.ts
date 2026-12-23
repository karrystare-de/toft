// The parts a screen of data is made of: SQL in colours, a diff as lines.
import { expect, it } from 'vitest'
import { changeSaid, hunksOf } from '../src/diff'
import { COLOURED_MAX, inField, linesOf, withEndsOf } from '../src/sql'
import { REAL } from './answers'

const kinds = (sql: string) => linesOf(sql).flat().filter(({ kind }) => kind).map(({ text, kind }) => [text, kind])

it('SQL is coloured by what each piece is, and nothing of it is lost', () => {
  const sql = "SELECT a, 'it''s :no' -- :no\nFROM \"from :x\" /* two\nlines */ WHERE b = :day AND c::text = %(who)s LIMIT 1.5e3"
  expect(kinds(sql)).toEqual([
    ['SELECT', 'word'], ["'it''s :no'", 'text'], ['-- :no', 'comment'], ['FROM', 'word'], ['/* two', 'comment'], ['lines */', 'comment'],
    ['WHERE', 'word'], [':day', 'bind'], ['AND', 'word'], ['%(who)s', 'bind'], ['LIMIT', 'word'], ['1.5e3', 'number'],
  ])
  expect(linesOf(sql).map((line) => line.map(({ text }) => text).join('')).join('\n')).toBe(sql)
})
it('a text that never ends, and a very long one, are shown whole', () => {
  for (const sql of ["SELECT 'open\nFROM x", '/* open', `SELECT ${'x, '.repeat(COLOURED_MAX)}`, '', '\n\n']) {
    expect(linesOf(sql).map((line) => line.map(({ text }) => text).join('')).join('\n')).toBe(sql)
  }
})
it('an edit keeps the line ends of the text it was made from', () => {
  expect(inField('a\r\nb\rc\n')).toBe('a\nb\nc\n')
  expect(withEndsOf('a\r\nb\r\n', 'a\nc\n')).toBe('a\r\nc\r\n')
  expect(withEndsOf('a\nb', 'a\r\nc')).toBe('a\nc')
  expect(withEndsOf('a\r\nb\n', 'a\nb\n')).toBe('a\nb\n') // it had both: one is as good as the other
})

it('a diff is its lines, each with its number before and after', () => {
  const diff = '--- a\n+++ b\n@@ -1,3 +1,3 @@\n one\n-two\n+2\n+@@ -9 +9 @@\n three\n@@ -20 +21,0 @@\n---- x\n\\ No newline at end of file\n'
  expect(hunksOf(diff)).toEqual([
    [
      { sign: ' ', was: 1, now: 1, text: 'one' }, { sign: '-', was: 2, now: null, text: 'two' }, { sign: '+', was: null, now: 2, text: '2' },
      { sign: '+', was: null, now: 3, text: '@@ -9 +9 @@' }, { sign: ' ', was: 3, now: 4, text: 'three' },
    ],
    [{ sign: '-', was: 20, now: null, text: '--- x' }],
  ])
  expect(hunksOf('')).toEqual([])
})
it('the server’s own diff has as many lines as it says', () => {
  const { diff, added, removed } = REAL.queries.diff
  const lines = hunksOf(diff).flat()
  expect([lines.filter(({ sign }) => sign === '+').length, lines.filter(({ sign }) => sign === '-').length]).toEqual([added, removed])
})
it('a change is said in words', () => {
  expect([[1, 0], [3, 1], [0, 2], [0, 0], [null, null]].map(([a, b]) => changeSaid(a ?? null, b ?? null))).toEqual([
    '1 line added', '3 lines added, 1 removed', '2 lines removed', '', '',
  ])
})
