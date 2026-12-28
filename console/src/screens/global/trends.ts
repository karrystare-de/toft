// The trends of all levels as they are drawn: the same columns for each, a day or a week, and one
// scale for the bars of them all.
import { monthDay, monthsOf, plus, weekday, WEEKDAYS, weekOf } from '../../days'
import { labelOf } from '../../levels'
import { humanSize, unitOf } from '../../size'
import { visible } from '../../text'
import { midnight } from '../../time'
import type { By, Counted, Grown, Held, Numbers, Stretch } from './shapes'
import { COMING, number } from './words'

const TALLEST = 46 // px
const SEEN = 2 // px: less of a bar would not be seen
const GAP = 2 // px, between the two parts of one
/** How high a bar's place is, and how wide a bar. */
export const PLACE = { height: 50, width: 26 }
const NOT_THERE = '–'
const UNKNOWN = '?'

/** The day the numbers were told on, and the day of another moment, by the reader's clock. */
export const dayOf = (iso: string): string => midnight(new Date(iso))

// -- the columns

interface Period {
  begins: string
  head: string
  under: string
  /** `week 51, 14 Dec to 20 Dec`. */
  title: string
  weekend: boolean
}
const beginsOf = (trends: Stretch[], by: By): string[] =>
  [...new Set(trends.filter((one) => one.by === by).map(({ begins }) => begins))].sort()

function periodsOf(trends: Stretch[], by: By, today: string): Period[] {
  return beginsOf(trends, by).map((begins, at, all) => {
    const [day, last] = [monthDay(begins, today), at === all.length - 1]
    if (by === 'day') {
      const name = WEEKDAYS[weekday(begins)] ?? ''
      return { begins, head: name, under: last ? 'so far' : String(Number(begins.slice(8))), title: `${name} ${day}`, weekend: weekday(begins) > 4 }
    }
    const title = `week ${weekOf(begins).week}, ${day} to ${last ? 'today' : monthDay(plus(begins, 6), today)}`
    return { begins, head: `W${weekOf(begins).week}`, under: last ? 'so far' : day, title, weekend: false }
  })
}
/** The months that there are numbers of: `November`, and the one that goes on, `December so far`. */
export const monthsIn = (trends: Stretch[]): { value: string; label: string }[] =>
  beginsOf(trends, 'month').map((begins, at, all) => ({ value: begins, label: monthsOf([begins]) + (at === all.length - 1 ? ' so far' : '') }))

// -- what is counted

/** A number of a level: null can't be read, and undefined is on its way. */
type Told = number | null | undefined
type Look = 'solid' | 'failed' | 'hatched'
interface Row {
  of: Counted | Grown
  name: string
  as?: 'hours' | 'size'
  /** It is how things were as the time ended, so of several it is the last. */
  ends?: true
  /** The number of those that it leaves out, as nobody can say what they add. */
  lacks?: Counted
  /** One thing may be in several of them, so they are not added up. */
  apart?: true
  /** More than none is marked. */
  bad?: true
  /** What a bar says of it, and of those that it `lacks`. */
  say: (told: string, n: Told, lacking: number) => string
}
export interface Measure {
  value: string
  label: string
  rows: readonly Row[]
  legend: readonly [Look, string][]
  /** The parts of a bar: the lower one, and the one on it. */
  parts: (one: Stretch) => [Told, Told]
  /** What the tallest bar is. */
  most: (n: number) => string
  note: string
  /** How the note goes on, by day or by week. */
  noteBy?: (by: 'day' | 'week') => string
  /** What `?` is, when it is more than what can't be read. */
  unknown?: string
  /** What `≥` is. */
  least?: string
}
const inHours = (seconds: number) => (seconds / 3600).toLocaleString('en', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
/** `1.5 h`. */
export const hoursIn = (seconds: number): string => (seconds ? `${seconds < 180 ? '<0.1' : inHours(seconds)} h` : '0 h')
const runs = (told: string, n: Told) => `${told} ${n === 1 ? 'run' : 'runs'}`
/** `1.5 h of job time and 2 jobs whose time is not known`. */
function timeOf(told: string, n: Told, lacking: number): string {
  const others = lacking ? `${number(lacking)} ${lacking === 1 ? 'job' : 'jobs'} whose time is not known` : ''
  return [...(others && !n ? [] : [`${told} of job time`]), ...(others ? [others] : [])].join(' and ')
}
/** The two parts of what are two numbers, when both are known. */
const apart = (a: Told, b: Told, parts: (a: number, b: number) => [number, number]): [Told, Told] =>
  (typeof a === 'number' && typeof b === 'number' ? parts(a, b) : [null, null])

export const MEASURES: readonly Measure[] = [
  {
    value: 'runs', label: 'Runs', legend: [['solid', 'did not fail'], ['failed', 'failed']],
    parts: (one) => apart(one.runs, one.failed, (all, failed) => [all - failed, failed]),
    most: (n) => runs(number(n), n), note: 'Failed is every run that failed, also one that ran well later. Job time is how long the runs took, added up.',
    least: '“≥” leaves out jobs that were killed or still run: nobody knows how long they worked.',
    unknown: '“?” is what can’t be read now, days whose runs were deleted (toft runs gc), or the time of such jobs alone.',
    rows: [
      { of: 'runs', name: 'Runs', say: runs },
      { of: 'failed', name: 'Failed', bad: true, say: (told) => `${told} failed` },
      { of: 'job_seconds', name: 'Job time', as: 'hours', lacks: 'jobs_untimed', say: timeOf },
    ],
  },
  {
    value: 'tasks', label: 'Tasks', legend: [['solid', 'done']], parts: (one) => [one.done, 0],
    most: (n) => `${number(n)} done`, note: 'Open and late are as they stood at the end. A task that waits for somebody is not late.',
    rows: [
      { of: 'done', name: 'Done', say: (told) => `${told} done` },
      { of: 'open', name: 'Open', ends: true, say: (told) => `${told} open` },
      { of: 'late', name: 'Late', ends: true, bad: true, say: (told) => `${told} late` },
    ],
  },
  {
    value: 'hours', label: 'Hours', legend: [['solid', 'meetings'], ['hatched', 'time blocks']], parts: (one) => [one.meeting_seconds, one.block_seconds],
    most: (n) => hoursIn(n), note: 'Hours up to now; what is still to come is in the schedule. A whole day has none.',
    rows: [
      { of: 'meeting_seconds', name: 'Meetings', as: 'hours', say: (told) => `${told} in meetings` },
      { of: 'block_seconds', name: 'Blocks', as: 'hours', say: (told) => `${told} in time blocks` },
    ],
  },
  {
    value: 'documents', label: 'Documents', legend: [['solid', 'created'], ['hatched', 'changed']], parts: (one) => [one.created, one.changed],
    most: (n) => `${number(n)} ${n === 1 ? 'document' : 'documents'}`, note: 'Changed counts documents, not saves:',
    noteBy: (by) => `one that was changed ${by === 'day' ? 'on two days is on' : 'in two weeks is in'} both, so they are not added up.`,
    rows: [
      { of: 'created', name: 'Created', say: (told) => `${told} created` },
      { of: 'changed', name: 'Changed', apart: true, say: (told) => `${told} changed` },
    ],
  },
  {
    value: 'lakes', label: 'Lakes', legend: [['solid', 'there before'], ['hatched', 'added']],
    parts: (one) => apart(one.lake_size, one.lake_growth, (size, grew) => (grew > 0 ? [size - grew, grew] : [size, 0])),
    most: humanSize, note: 'Size is at the end. Growth is what came, less what went.',
    unknown: '“?” is what can’t be read now, or what a table’s log doesn’t tell any more: old entries of it are cleaned up.',
    rows: [
      { of: 'lake_size', name: 'Size', as: 'size', ends: true, say: (told) => told },
      { of: 'lake_growth', name: 'Growth', as: 'size', say: (told, n) => (n === null ? 'growth not known' : `${told.replace('−', '')} ${n && n < 0 ? 'less' : 'more'}`) },
    ],
  },
]

/** How the numbers of a row are written: all in one unit, which its name says. */
interface Unit { name: string; each: number; places: number }
function unitFor({ of, as }: Row, lines: Stretch[]): Unit {
  if (!as) return { name: '', each: 1, places: 0 }
  const most = Math.max(...lines.map((one) => Math.abs(one[of] ?? 0)))
  const { unit, each } = as === 'hours' ? { unit: 'h', each: 3600 } : unitOf(most || 2 ** 20)
  return { name: unit, each, places: each === 1 || most / each >= 100 ? 0 : 1 }
}
/** `1,204`, `0`, `<0.1`, `−512`. */
function said(n: Told, { each, places }: Unit): string {
  if (n === undefined) return COMING
  if (n === null) return UNKNOWN
  if (!n) return '0'
  const [many, least] = [Math.abs(n) / each, 10 ** -places]
  const told = many < least / 2 ? `<${least.toFixed(places)}` : many.toLocaleString('en', { minimumFractionDigits: places, maximumFractionDigits: places })
  return n < 0 ? `−${told}` : told
}
const AT_LEAST = '≥'
/** How many a number leaves out, of which nobody can say what they add. */
const lackingIn = ({ lacks }: Row, lines: Stretch[]): number => (lacks ? lines.reduce((sum, one) => sum + (one[lacks] ?? 0), 0) : 0)
function inAll(row: Row, lines: Stretch[]): Told {
  // null where it lacks all there is: that is said of the sum, and hides none of the others
  const all = lines.map((one) => one[row.of] ?? (lackingIn(row, [one]) ? 0 : one[row.of]))
  if (row.ends) return all.at(-1)
  if (all.includes(null)) return null
  if (all.includes(undefined)) return undefined
  return all.reduce<number>((sum, n) => sum + (n ?? 0), 0) || (lackingIn(row, lines) ? null : 0)
}

// -- as they are drawn

export interface Bar { title: string; weekend: boolean; parts: { look: Look; y: number; height: number }[] }
export interface Trend {
  level: string
  /** `archived 30 Nov`, or ''. */
  gone: string
  /** Why nothing of it is drawn. */
  none: string
  bars: Bar[]
  rows: { name: string; cells: { said: string; bad: boolean; weekend: boolean }[]; all: string }[]
}
export interface Drawn { heads: Period[]; levels: Trend[]; scale: string; notes: string }

export function drawn(numbers: Numbers, measure: Measure, by: 'day' | 'week'): Drawn {
  const today = dayOf(numbers.at)
  const heads = periodsOf(numbers.trends, by, today)
  const lines = numbers.trends.filter((one) => one.by === by)
  const most = Math.max(0, ...lines.map((one) => measure.parts(one).reduce<number>((sum, n) => sum + (n ?? 0), 0)))
  const rows = measure.rows.map((row) => ({ ...row, unit: unitFor(row, lines) }))
  const high = (n: Told) => (n ? Math.max(SEEN, Math.round((n / most) * TALLEST)) : 0)

  function barOf(one: Stretch): Bar['parts'] {
    const [low, top] = measure.parts(one).map(high) as [number, number]
    const looks = measure.legend.map(([look]) => look)
    return [
      { look: looks[0] ?? 'solid', y: PLACE.height - low, height: low },
      { look: looks[1] ?? 'solid', y: PLACE.height - low - (low ? GAP : 0) - top, height: top },
    ].filter(({ height }) => height)
  }
  function trendOf(level: Held): Trend {
    const archived = level.archived_at && dayOf(level.archived_at)
    const mine = lines.filter((one) => one.level === level.name)
    const there = heads.map((head) => ({ head, one: mine.find(({ begins }) => begins === head.begins) }))
    const absent = ({ begins }: Period) => (archived && begins > archived ? 'archived' : 'not made yet')
    const tell = (one: Stretch) => rows.map((row) => row.say(`${said(one[row.of], row.unit)}${row.unit.name && ` ${row.unit.name}`}`, one[row.of], lackingIn(row, [one]))).join(', ')
    const least = (row: Row, n: Told, of: Stretch[]) => (n && lackingIn(row, of) ? AT_LEAST : '')
    return {
      level: level.name,
      gone: archived ? `archived ${monthDay(archived, today)}` : '',
      none: whyNone(level, mine, archived),
      bars: there.map(({ head, one }) => ({
        title: `${visible(labelOf(level.name))}, ${head.title}: ${one ? tell(one) : absent(head)}`, weekend: head.weekend, parts: one ? barOf(one) : [],
      })),
      rows: rows.map((row) => {
        const all = inAll(row, mine)
        return {
          name: row.unit.name ? `${row.name}, ${row.unit.name}` : row.name,
          cells: there.map(({ head, one }) => ({ said: one ? least(row, one[row.of], [one]) + said(one[row.of], row.unit) : NOT_THERE, bad: !!row.bad && !!one?.[row.of], weekend: head.weekend })),
          all: row.apart ? '' : `${least(row, all, mine)}${said(all, row.unit)}${row.ends && typeof all === 'number' ? ' now' : ''}`,
        }
      }),
    }
  }
  function whyNone(level: Held, mine: Stretch[], archived: string | null): string {
    if (!mine.length) {
      const before = archived ? `Archived ${monthDay(archived, today)}, before these ${by}s.` : `Nothing is told of it for these ${by}s.`
      return by === 'day' && numbers.trends.some((one) => one.level === level.name && one.by === 'week') ? `${before} By week shows it.` : before
    }
    const isNew = dayOf(level.created_at) === today && mine.every((one) => measure.rows.every(({ of }) => one[of] === 0))
    return isNew ? 'Made today: nothing to count yet.' : ''
  }

  const levels = numbers.levels.map(trendOf)
  const cells = new Set(levels.filter(({ none }) => !none).flatMap((one) => one.rows.flatMap((row) => row.cells.map((cell) => cell.said))))
  return {
    heads, levels,
    scale: most ? `Same scale for every level: the tallest bar is ${measure.most(most)}.` : '',
    notes: [
      measure.note, ...(measure.noteBy ? [measure.noteBy(by)] : []),
      ...(by === 'day' && heads.length > 1 ? [`The last ${heads.length} days.`] : []),
      ...(cells.has(NOT_THERE) ? ['“–” is before a level was made, or after it was archived.'] : []),
      ...(measure.least && [...cells].some((one) => one.startsWith(AT_LEAST)) ? [measure.least] : []),
      ...(cells.has(UNKNOWN) ? [measure.unknown ?? '“?” is what can’t be read now.'] : []),
    ].join(' '),
  }
}
