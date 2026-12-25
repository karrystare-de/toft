// The texts that the server makes of each Arrow type (`src/toft/console/rows.py`), as the page reads them:
// in what order they sort, and what Excel has of them. `cells.json` has them from the smallest on, a null
// last, with what each must be in Excel; the server's own test writes it (test_rows.py).
import { expect, it } from 'vitest'
import { clipOf } from '../src/gridcopy'
import { sorted, wayOf, type Way } from '../src/gridsort'
import EVERY from './cells.json'

interface Every { type: string; kind: string; cells: (string | null)[]; excel: (string | null)[] }
const each = (EVERY as Every[]).map((one) => [one.type, one] as const)
/** What the table says that a cell is: by its class, and `x:num`. */
const IS: Record<string, string> = { xt: 'text', xi: 'number', xd: 'day', xm: 'moment', xf: 'moment' }

it.each(each)('%s sorts by its values, whichever way they came', (_, { kind, cells }) => {
  const some = cells.slice(0, -1)
  const by = (came: (string | null)[], way: Way) => [...sorted(came.map((cell) => [cell]), { kind }, { column: 0, way })].map((at) => came[at])
  for (const came of [[...cells].reverse(), [...cells.slice(3), ...cells.slice(0, 3)]]) {
    expect(by(came, 'up')).toEqual([...some, null])
    expect(by(came, 'down')).toEqual([...some.reverse(), null])
    some.reverse()
  }
})
it.each(each)('%s arrives in Excel as what it is, with every letter of its text', (_, { type, kind, cells, excel }) => {
  const clip = clipOf([{ name: 'a', type, kind }], cells.map((cell) => [cell]), false)
  const found = [...new DOMParser().parseFromString(clip.html, 'text/html').querySelectorAll('td')]
  expect(found.map((cell) => cell.textContent)).toEqual(cells.map((cell) => cell ?? ''))
  expect(found.map((cell, at) => (cells[at] === null ? null : IS[cell.className] ?? 'number'))).toEqual(excel)
  for (const cell of found) if (cell.hasAttribute('x:num')) expect(cell.getAttribute('x:num')).toBe(cell.textContent)
  expect(clip.text.split('\r\n')).toEqual(cells.map((cell) => cell ?? ''))
})
it('no length of time is called old', () => {
  for (const [type, { kind }] of each) if (/duration|interval|time(32|64)/.test(type)) expect(wayOf({ type, kind }, 'up')).toBe('smallest first')
})
