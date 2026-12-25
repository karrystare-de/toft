// The rows that came, in the order of one column's values. Each value is compared by what its text
// says, to the last digit: as one of the browser's numbers, two ids of 17 digits would be the same.
// The server makes the texts (`page_of` in src/toft/console/rows.py), and the patterns here follow it:
// `tests/cells.json` has a column of every type as it says them, for both sides' tests.
import type { GridCell, GridColumn } from './components/DataGrid.vue'

export type Way = 'up' | 'down'
export interface Sorting { column: number; way: Way }
type Compare<K> = (one: K, other: K) => number

const NUMBER = /^([+-]?)(\d*)(?:\.(\d*))?(?:e([+-]?\d+))?$/i
/** A number as `sign` times 0.`digits` times 10 to the power of `high`; NaN and what is none after all
 * of them, as databases have it. */
interface Numeral { rank: number; sign: number; high: number; digits: string; text: string }
function numeral(text: string): Numeral {
  const [, minus, whole = '', part = '', power = '0'] = NUMBER.exec(text) ?? []
  const none = { sign: 1, high: 0, digits: '', text }
  if (!whole && !part) return { ...none, rank: text === '-Infinity' ? -1 : text === 'Infinity' ? 1 : text === 'NaN' ? 2 : 3 }
  const [all] = [whole + part]
  const digits = all.replace(/^0+/, '')
  if (!digits) return { ...none, rank: 0, sign: 0 }
  return { rank: 0, sign: minus === '-' ? -1 : 1, high: whole.length + Number(power) - (all.length - digits.length), digits: digits.replace(/0+$/, ''), text }
}
const byText: Compare<string> = (one, other) => (one < other ? -1 : one > other ? 1 : 0)
const byNumber: Compare<Numeral> = (one, other) => one.rank - other.rank || one.sign - other.sign
  || (one.rank ? byText(one.text, other.text) : one.sign * (one.high - other.high || byText(one.digits, other.digits)))

const MOMENT = /^(-?\d{4,})-(\d\d)-(\d\d)(?:[ T](\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?(?:([+-])(\d\d):?(\d\d)(?::(\d\d))?)?)?$/
const LENGTH = /^(-?)(?:(\d+) days? )?(\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?$/ // and a time of day
const COUNTED = /^(-?\d+) (days|s|ms|us|ns) from 1970-01-01$/ // one that no calendar holds
const INTERVAL = /^MonthDayNano\(months=(-?\d+), days=(-?\d+), nanoseconds=(-?\d+)\)$/ // a month is 30 days, as databases sort them
const NANO = { days: 86_400_000_000_000n, s: 1_000_000_000n, ms: 1_000_000n, us: 1000n, ns: 1n }
const nanoOf = (seconds: number, part = '') => BigInt(seconds) * NANO.s + BigInt(part.padEnd(9, '0'))
const clock = (hours = '0', minutes = '0', seconds = '0') => Number(hours) * 3600 + Number(minutes) * 60 + Number(seconds)
/** A moment, with its zone's offset taken off, or a length of time, in billionths of a second; null for
 * a text that is neither. */
function instant(text: string): bigint | null {
  const at = MOMENT.exec(text)
  if (at) {
    const [, year, month, day, h, m, s, part, sign, oh, om, os] = at
    const midnight = new Date(0).setUTCFullYear(Number(year), Number(month) - 1, Number(day)) / 1000
    return nanoOf(midnight + clock(h, m, s) - (sign === '-' ? -1 : 1) * clock(oh, om, os), part)
  }
  const [, minus, days = '0', h, m, s, part] = LENGTH.exec(text) ?? []
  if (h !== undefined) return nanoOf(Number(days) * 86_400 + clock(h, m, s), part) * (minus ? -1n : 1n)
  const [, months, more = '0', nano = '0'] = INTERVAL.exec(text) ?? []
  if (months !== undefined) return (BigInt(months) * 30n + BigInt(more)) * NANO.days + BigInt(nano)
  const [, count, unit] = COUNTED.exec(text) ?? []
  return count === undefined ? null : BigInt(count) * NANO[unit as keyof typeof NANO]
}
interface Moment { at: bigint | null; text: string }
const byTime: Compare<Moment> = ({ at: one, text }, { at: other, text: its }) =>
  (one === null || other === null ? Number(one === null) - Number(other === null) || byText(text, its) : one < other ? -1 : one > other ? 1 : 0)

// one language for everybody, so that two people see the same rows first
const LETTERS = new Intl.Collator('en')
const byLetters: Compare<string> = (one, other) => LETTERS.compare(one, other) || byText(one, other)

/** The places of `rows` in the order of `column`: a null last either way, and rows with the same value
 * as they came. A text that is cut goes by what is here of it. */
export function sorted(rows: readonly (readonly GridCell[])[], { kind }: Pick<GridColumn, 'kind'>, { column, way }: Sorting): Uint32Array {
  const some: number[] = []
  const none: number[] = []
  const texts = rows.map((row, at) => {
    const cell = row[column] ?? null
    ;(cell === null ? none : some).push(at)
    return cell === null ? '' : typeof cell === 'string' ? cell : `${cell.cut}…`
  })
  const put = <K>(key: (text: string) => K, compare: Compare<K>) => {
    const keys = texts.map(key)
    const sign = way === 'up' ? 1 : -1
    some.sort((one, other) => sign * compare(keys[one] as K, keys[other] as K) || one - other)
  }
  if (kind === 'number') put(numeral, byNumber)
  else if (kind === 'time') put((text) => ({ at: instant(text), text }), byTime)
  else put((text) => text, kind === 'text' ? byLetters : byText)
  return Uint32Array.from([...some, ...none])
}

/** How `sorted` puts them, in words. */
export function wayOf({ kind, type }: Pick<GridColumn, 'kind' | 'type'>, way: Way): string {
  const [up, down] = kind === 'number' || /^(time(32|64)|duration|month_day_nano)/.test(type) ? ['smallest', 'largest']
    : kind === 'time' ? ['oldest', 'newest'] : kind === 'yes_no' ? ['false', 'true'] : ['A to Z', 'Z to A']
  const said = way === 'up' ? up : down
  return said.includes(' to ') ? said : `${said} first`
}
