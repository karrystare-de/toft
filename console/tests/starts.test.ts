// Where the cursor stands as a text opens (`starts.ts`). `¦` is where.
import { Text } from '@codemirror/state'
import { expect, it } from 'vitest'
import { spotAt, type Start, startOf } from '../src/editor/starts'

const docOf = (marked: string) => Text.of(marked.replace('¦', '').split('\n'))
const opens = (marked: string, start: Start) => {
  const doc = docOf(marked)
  const at = startOf(doc, start)
  return `${doc.sliceString(0, at)}¦${doc.sliceString(at)}`
}

it.each([
  ['under the first heading', '## Problem\n¦\n## Goals\n'], ['also when words come before it', 'said\n\n# One\n¦text\n'], ['one that is underlined', 'One\n===\n¦\ntext'],
  ['at the start of a text with none', '¦one\ntwo'], ['of an empty one', '¦'], ['behind a heading that ends the text', '# One¦'], ['past one in a block of code', '```\n# no\n```\n# One\n¦'],
])('a text nobody opened yet: %s', (_what, text) => { expect(opens(text, { kept: null })).toBe(text) })

it.each([
  ['behind its last line', '## Plan\n\n- [ ] a\n\n## Log\n\n- 9:00 one\n- 10:00 two¦\n\n## Open questions\n'], ['under its heading while it is empty', '## Plan\n\n## Log\n¦\n## Open questions\n'],
  ['with more headings in it', '## Log\n\n### Noon\n\nate¦\n\n## Open questions\n'], ['at the end of the text', '## Plan\n\n## Log\n\ntwo¦'], ['with empty lines after it', '## Log\n\ntwo¦\n\n\n'],
  ['with nothing behind its heading', '## Plan\n\n## Log¦'], ['with a heading right behind it', '## Log\n¦## Open questions'], ['in other letters', '# *LOG*\none¦'],
  ['behind a block of code, not in its fence', '## Log\n\n```\na\n```\n¦\n## Open'], ['and of one that ends the text', '## Log\n\n```\na\n```¦'], ['past a # in code', '## Log\n\n```\n# a\n```\nb¦\n\n## Open'],
])('today’s log: %s', (_what, text) => { expect(opens(text, { kept: { line: 1, letter: 0 }, log: true })).toBe(text) })

it('today’s log without a Log section opens as any other text', () => {
  expect(opens('## Plan\nab¦c\n', { kept: { line: 2, letter: 2 }, log: true })).toBe('## Plan\nab¦c\n')
  expect(opens('## Plan\n¦abc\n', { kept: null, log: true })).toBe('## Plan\n¦abc\n')
})
it('where it was last, and as near as it can be in a text that is shorter now', () => {
  const text = 'one\ntwo\nthree'
  const cases: [number, number, string][] = [[2, 1, 'one\nt¦wo\nthree'], [2, 9, 'one\ntwo¦\nthree'], [9, 2, 'one\ntwo\nth¦ree'], [3, 99, 'one\ntwo\nthree¦']]
  for (const [line, letter, want] of cases) expect(opens(text, { kept: { line, letter } })).toBe(want)
})
it('says a place as a line and a letter, and finds it again', () => {
  const doc = docOf('one\n\nthree')
  for (let at = 0; at <= doc.length; at += 1) expect(startOf(doc, { kept: spotAt(doc, at) })).toBe(at)
  expect(spotAt(doc, 7)).toEqual({ line: 3, letter: 2 })
})
