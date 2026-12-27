// What the box takes a text for, by the cases that the window of `toft capture --window` is held to
// too (`tests/unit/capture/test_words.py`): the two are one rule, written twice.
import { describe, expect, it } from 'vitest'
import { HINTS, stayWords } from '../src/screens/inbox/words'
import { isAddress, KINDS, linesOf, takenAs } from '../src/screens/inbox/capturing'
import { type Read, saidOfRead } from '../src/screens/tasks/tasks'
import { humanSize } from '../src/size'
import { visible } from '../src/text'
import cases from './capture.json'

describe('what the box and the window take a text for', () => {
  it.each(cases.address)('%j is a web address and nothing else: %s', (text, is) => {
    expect(isAddress(text as string)).toBe(is)
  })
  it.each(cases.lines)('%j has %d lines', (text, count) => {
    expect(linesOf(text as string)).toBe(count)
  })
  it.each(cases.names)('a file %j of %s at %s is %j', (name = '', type, at = '', called) => {
    expect(takenAs(new File([], name, { type }), new Date(at)).name).toBe(called)
  })
})
describe('what the box and the window say', () => {
  it('of what stays in a title', () => {
    for (const [left, words] of cases.stay) expect(stayWords(left as Read[])).toBe(words)
  })
  it('of what was read off a line, of sizes, and of what does not show', () => {
    for (const [one, today, words] of cases.read) expect(saidOfRead(one as Read, today as string)).toBe(words)
    for (const [size, words] of cases.sizes) expect(humanSize(size as number)).toBe(words)
    for (const [text, shown] of cases.shown) expect(visible(text as string)).toBe(shown)
  })
  it('in the empty box, for each kind', () => {
    expect(KINDS.map((kind) => HINTS[kind])).toEqual(cases.hints)
  })
})
