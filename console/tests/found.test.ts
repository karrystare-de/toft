// The place of what a search showed, found again in the text that opens. The server's own snippets are the
// answers (`tests/found.json`, written by `toft.core.search`, whose tests read the same).
import { describe, expect, it } from 'vitest'
import { matchesOf, placeOf } from '../src/found'
import cases from './found.json'
import pairs from './foundpairs.json'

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

it('is the server’s in random texts too, with letters that others part otherwise', () => {
  type Pair = [text: string, typed: string, snippet: string | null, at: number | null, count: number]
  let earlier = 0
  for (const [text, typed, snippet, at, count] of pairs as unknown as Pair[]) {
    const matches = matchesOf(text, typed)
    const shown = JSON.stringify([text, typed])
    expect(matches.map(({ from, to }) => to > from), shown).toEqual(Array.from({ length: count }, () => true))
    if (snippet === null || at === null) continue
    const nth = placeOf(text, matches, snippet)
    const letters = nth === null ? Infinity : [...text.slice(0, matches[nth]?.from).normalize('NFC')].length
    expect(letters, shown).toBeLessThanOrEqual(at)
    if (letters < at) earlier += 1 // another place has the very same line: the first of them is as good
  }
  expect(earlier).toBeLessThan(5)
})

it('is a word from its start: what only ends so, or has it in its middle, is not found', () => {
  const text = 'Reorder the preorders. Orders, an order-by and the_orders.'
  expect(matchesOf(text, 'order').map(({ from, to }) => text.slice(from, to))).toEqual(['Orders', 'order', 'orders'])
})

it('is a long word too, though it is typed with marks of their own characters', () => {
  const word = 'ệ'.repeat(100)
  expect(matchesOf(`see ${word} there`, word.normalize('NFD'))).toEqual([{ from: 4, to: 104, word: 0 }])
})

describe('in a text that changed since', () => {
  const line = 'We keep the orders for seven years, and the orders of a year in one file.'
  const snippet = '…ing of note is said here. We keep the **orders** for seven years, and the **orders** of a year in one file. Nothing of note is said here. Nothing…'
  /** The line of `text` where the hit is, and its letter in it. */
  const place = (text: string, shown = snippet, typed = 'orders') => {
    const matches = matchesOf(text, typed)
    const at = matches[placeOf(text, matches, shown) ?? -1]?.from
    return at === undefined ? null : [lineAt(text, at), at - text.lastIndexOf('\n', at - 1)]
  }
  it('is the very line while it stands there, whatever is written near it', () => {
    expect(place(`${LONG}${line}\n${LONG}`)).toEqual([21, 13])
    expect(place(`${LONG}${line}\nAsk Lan about it.\n${LONG}`)).toEqual([21, 13])
    expect(place(`${LONG}${line}`)).toEqual([21, 13]) // and what was under it is gone
    expect(place(`Orders are loaded at six.\r\n\r\nThe keep.\r\n${line}\r\nOrders again.`)).toEqual([4, 13])
    expect(place(`Its orders\n\n${line}`)).toEqual([3, 13]) // one that has nothing else says little: the line does
  })
  it('is the first of several that fit as well', () => {
    expect(place(`One.\n${line}\nTwo.\n${line}\n`)).toEqual([2, 13])
  })
  it('is nowhere when what was shown is no longer said so', () => {
    for (const now of ['We drop the orders for seven years, and the orders of a year in one file.', 'We keep the orders for six years.', line.replace('orders for', 'Orders for'), '# Orders'])
      expect(place(`${LONG}${now}\n${LONG}`)).toBe(null)
    expect(place(`${LONG}We keep nothing.\n`)).toBe(null)
  })
  it('is no short line that only fits as far as it goes', () => {
    const shown = 'Loads. the **orders** table is loaded at six each day Ask Lan. '
    for (const now of ['orders', 'orders table', 'the orders', '- orders', '**orders**', 'the orders table i', 'orders orders orders orders'])
      expect(place(`Its page.\n${now}\nAsk Bo.`, shown), now).toBe(null)
    // nor by the other words that were found: they are what any line has that was found
    expect(place('Its page.\norders and deliveries', 'the **orders** and **deliveries** are kept', 'orders deliveries')).toBe(null)
    expect(place('Its page.\nthe orders table is\nAsk Bo.', shown)).toEqual([2, 5]) // ten letters: just enough
    expect(place('Loads.\nthe orders table is loaded at six each day\nAsk Bo.', shown)).toEqual([2, 5])
  })
  it('is the line also where a long one was cut to be shown', () => {
    const long = `${'word '.repeat(40)}orders ${'then '.repeat(40)}`
    const shown = `…${'word '.repeat(12).slice(1)}**orders** ${'then '.repeat(12).slice(0, 58)}…`
    expect(place(long, shown)).toEqual([1, 201])
    expect(place(`Another.\n${long}\nAnother.`, shown)).toEqual([2, 201])
    expect(place(`Another.\n${long.replace('then', 'and')}\nAnother.`, shown)).toBe(null)
  })
  it('is one of a word with signs of its own beside it', () => {
    expect(place('Above.\n2*orders*3 and *so on*, daily\nBelow.', 'Was. 2***orders***3 and *so on*, daily Under. ')).toEqual([2, 3])
  })
})

it('ends with the marks of its last letter, and is never empty', () => {
  const text = '1\ufe0f\u20e3 \u0928\u092e\u0938\u094d\u0924\u0947 \u0e44\u0e17\u0e22 s\u0301\u0301, \u0301'
  const matches = matchesOf(text, '1 \u0928\u092e\u0938\u094d\u0924\u0947 \u0e44 s')
  expect(matches.map(({ from, to }) => text.slice(from, to))).toEqual(['1\ufe0f\u20e3', '\u0928\u092e\u0938\u094d\u0924\u0947', '\u0e44\u0e17\u0e22', 's\u0301\u0301'])
})
