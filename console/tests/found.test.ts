// The place of what a search showed, found again in the text that opens. The server's own snippets are the
// answers (`tests/found.json`, written by `toft.core.search`, whose tests read the same).
import { describe, expect, it } from 'vitest'
import { matchesOf, placeOf } from '../src/found'
import cases from './found.json'

type Said = string | (string | [string, number])[]
interface Case { what: string; typed: string; text: Said; snippet: string | null; line: number | null; letters: string | null }
const said = (text: Said) => (typeof text === 'string' ? text : text.map((one) => (typeof one === 'string' ? one : one[0].repeat(one[1]))).join(''))
const CASES = cases as unknown as Case[]
const LONG = 'Nothing of note is said here.\n'.repeat(20)
const lineAt = (text: string, at: number) => text.slice(0, at).split(/\r\n|\r|\n/).length

describe('the place of a match', () => {
  it.each(CASES)('$what', ({ typed, text, snippet, line, letters }) => {
    const all = said(text)
    const matches = matchesOf(all, typed)
    if (snippet === null) return expect(matches).toEqual([])
    const at = matches[placeOf(all, matches, snippet) ?? -1]
    expect(at && [lineAt(all, at.from), all.slice(at.from, at.to)]).toEqual([line, letters])
  })
})

it('is a word from its start: what only ends so, or has it in its middle, is not found', () => {
  const text = 'Reorder the preorders. Orders, an order-by and the_orders.'
  expect(matchesOf(text, 'order').map(({ from, to }) => text.slice(from, to))).toEqual(['Orders', 'order', 'orders'])
})

describe('in a text that changed since', () => {
  const was = `${LONG}We keep the orders for seven years.\n${LONG}`
  const snippet = (CASES.find(({ what }) => what === 'one word, once') as Case).snippet as string
  it('is where the same words stand, and not where others were written before them', () => {
    const now = `# Load\n\nOrders are loaded at six.\n${LONG}# Load\n\nThe orders of a day.\n`
    const matches = matchesOf(now, 'orders')
    expect(matches).toHaveLength(2)
    expect(placeOf(now, matches, snippet)).toBe(null) // the line before it is another by now
    expect(placeOf(now.replace(`${LONG}# Load`, '# Load'), matches, snippet)).toBe(null)
  })
  it('is nowhere when what was shown is no longer said so', () => {
    const now = was.replace('We keep the orders', 'We drop the orders')
    expect(placeOf(now, matchesOf(now, 'orders'), '…ing of note is said here. We keep the **orders** for seven years. Nothing of note is said here. Nothing…')).toBe(null)
  })
})
