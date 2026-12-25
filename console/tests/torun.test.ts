// The line that a refusal says, moved from the part that was sent to the text it is a part of.
import { expect, it } from 'vitest'
import { movedBy } from '../src/screens/queries/torun'

const issue = (message: string) => ({ code: 'SQL_NOT_READ', message, hint: null, at: { line: 2, column: 6, length: 5 } })
it.each([
  ['line 2: regin: there is no such column', 'line 5: regin: there is no such column'],
  ['line 2, at the end: the SQL ends too early', 'line 5, at the end: the SQL ends too early'],
  ['line 4, at the end: the SQL ends too early', 'line 7, at the end: the SQL ends too early'], // its last word begins two lines before
  ['the SQL has a word too many: see line 2: there', 'the SQL has a word too many: see line 2: there'], // not toft's line
])('%s', (said, moved) => {
  expect(movedBy(issue(said), 3)).toMatchObject({ message: moved, at: { line: 5, column: 6 } })
  expect(movedBy(issue(said), 0)).toEqual(issue(said))
})
it('a refusal with no place stays as it is', () => {
  const none = { code: 'DB_FAILED', message: 'line 2: a word', hint: null, at: null }
  expect(movedBy(none, 3)).toBe(none)
})
