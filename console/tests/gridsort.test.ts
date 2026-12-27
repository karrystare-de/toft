// The order of a grid's rows by one column (`gridsort.ts`): each value to its last digit.
import { expect, it } from 'vitest'
import type { GridCell } from '../src/components/DataGrid.vue'
import { sorted, type Way, wayOf } from '../src/gridsort'

/** One column, sorted: its values in the order they show in. */
function by(kind: string, cells: GridCell[], way: Way = 'up'): GridCell[] {
  return [...sorted(cells.map((cell) => ['x', cell]), { kind }, { column: 1, way })].map((at) => cells[at] ?? null)
}
/** Whatever order they come in: from the last to the first, and the other half first. */
function always(kind: string, cells: GridCell[]): void {
  const half = Math.floor(cells.length / 2)
  for (const some of [[...cells].reverse(), [...cells.slice(half), ...cells.slice(0, half)]]) {
    expect(by(kind, some)).toEqual(cells)
    expect(by(kind, some, 'down')).toEqual([...cells].reverse())
  }
}

it('numbers go by all of their digits, also where the browser’s own would be the same', () => {
  expect(Number('9007199254740993') === Number('9007199254740992')).toBe(true)
  always('number', ['-9007199254740993', '-9007199254740992', '-1', '9007199254740992', '9007199254740993'])
  always('number', ['-12345678901234567890.13', '-12345678901234567890.12', '0', '0.00000000000000000001', '12345678901234567890.12', '12345678901234567890.123', '12345678901234567890.13'])
})
it('numbers go by what they are, however they are written', () => {
  always('number', ['-Infinity', '-1e+300', '-10', '-9.5', '-0.5', '0', '1e-7', '0.05', '0.5', '2', '10', '99', '1e+20', '100000000000000000001', '1.5e+300', 'Infinity', 'NaN'])
})
it('the same number is no smaller for being written shorter, and those rows stay as they came', () => {
  const same: GridCell[] = ['1.50', '1.5', '01.500', '15e-1', '0.15e1', '+1.5']
  expect(by('number', same)).toEqual(same)
  expect(by('number', same, 'down')).toEqual(same)
  const none: GridCell[] = ['0', '-0', '0.000', '0e5']
  expect(by('number', none)).toEqual(none)
})
it('a null comes last both ways, and an empty text first of all texts', () => {
  expect(by('number', [null, '2', null, '1'])).toEqual(['1', '2', null, null])
  expect(by('number', [null, '2', null, '1'], 'down')).toEqual(['2', '1', null, null])
  expect(by('text', ['b', null, '', 'a'])).toEqual(['', 'a', 'b', null])
})
it('days and moments go by when they were, to the last billionth of a second', () => {
  always('time', ['0099-12-31', '1969-12-31', '1970-01-01', '2026-02-28', '2026-03-01', '9999-12-31'])
  always('time', ['1969-12-31 23:59:59.999999999', '1970-01-01 00:00:00', '2026-12-01 09:05:07', '2026-12-01 09:05:07.000000001', '2026-12-01 09:05:07.5', '2026-12-01 09:05:08'])
})
it('a moment with a zone goes by the moment, not by what its clock showed', () => {
  // the hour that comes twice as summer time ends, and an offset from before there were zones
  always('time', ['1890-01-01 00:53:28+00:53:28', '1890-01-01 00:53:10+00:53', '2026-10-25 02:30:00+02:00', '2026-10-25 02:10:00+01:00', '2026-10-25 02:20:00+01:00', '2026-10-24 23:00:00-05:00'])
})
it('a moment that no calendar holds goes by its number, with those that one does', () => {
  always('time', ['-9223372036854775808 us from 1970-01-01', '-62135596800001 ms from 1970-01-01', '2026-12-01 00:00:00', '9223372036854775806 us from 1970-01-01', '9223372036854775807 us from 1970-01-01', '9223372036854775807 s from 1970-01-01'])
})
it('lengths of time go by how long they are, and a time of day by the day', () => {
  always('time', ['-2 days -00:00:01', '-1 day -09:05:07', '-00:00:01', '-00:00:00.5', '00:00:00', '00:00:00.5', '23:59:59', '1 day', '10 days'])
  always('time', ['00:00:00', '09:05:07.25', '09:05:07.3', '12:00:00'])
})
it('an interval goes by all of its parts, each with its own sign, and a month as 30 days', () => {
  always('time', ['-1 year -1 month', '-1 month', '-1 month 2 days', '-1 day', '-1 day 03:00:00', '-00:00:03', '00:00:00', '1 month -29 days -00:00:01', '1 day', '1 day 00:00:00.000000001', '30:00:00', '1 month', '1 month 2 days 03:00:00', '10 months', '1 year', '1 year 1 day', '178956970 years 7 months 2147483647 days 2562047:47:16.854775807'])
  const same: GridCell[] = ['1 month', '30 days', '720:00:00']
  expect(by('time', same)).toEqual(same)
  expect(by('time', ['not a length', '1 day', ''])).toEqual(['1 day', '', 'not a length'])
})
it('texts go by their letters, whatever their case and their accents', () => {
  always('text', ['Aachen', 'ärger', 'Berlin', 'berlin 2', 'Đức', 'zebra', 'Zürich'])
})
it('a text that is cut goes by what is here of it, and comes after one that is no longer', () => {
  const [short, long, longer] = ['note', { cut: 'note', size: 900 }, { cut: 'notes', size: 700 }] as const
  expect(by('text', [longer, long, short])).toEqual([short, long, longer])
})
it('yes or no, bytes and lists go by their text', () => {
  always('yes_no', ['false', 'true'])
  always('binary', ['0x', '0x00ff', '0x01', '0xff'])
})
it('what way it is, is said for what there is', () => {
  const said = (kind: string, type = '') => (['up', 'down'] as const).map((way) => wayOf({ kind, type }, way))
  expect(said('number')).toEqual(['smallest first', 'largest first'])
  expect(said('time', 'timestamp[us]')).toEqual(['oldest first', 'newest first'])
  expect(said('time', 'date32[day]')).toEqual(['oldest first', 'newest first'])
  expect(said('time', 'duration[us]')).toEqual(['smallest first', 'largest first'])
  expect(said('time', 'time64[us]')).toEqual(['smallest first', 'largest first'])
  expect(said('text')).toEqual(['A to Z', 'Z to A'])
  expect(said('yes_no')).toEqual(['false first', 'true first'])
})
