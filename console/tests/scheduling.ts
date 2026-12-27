// A console with the schedule of `answers.json`: each week and month that it holds, and nothing on in any
// other one. It is Thursday 24 December 2026, 09:12.
import { REAL, weekOf } from './answers'
import { type Answers, type Asked, undoneBy } from './page'

const SCHEDULE = '/api/levels/acme/schedule'
const { entry, read, plan, free, brought, counts, created, moved, notes, put_back: putBack } = REAL.schedule
const HELD = (['week', 'month', 'today', 'summer', 'autumn', 'empty'] as const).map(weekOf)
export const REVIEW = entry.series.id

export const daysAsked = ({ query: { when = '' } }: Asked): object => {
  const [from = '', to = ''] = when === 'today' ? ['2026-12-24', '2026-12-24'] : when.split('..')
  return HELD.find((one) => one.from === from && one.to === to) ?? { ...weekOf('empty'), from, to }
}
/** One of `answers.json`, on the day that is asked for. */
const whole = (one: { on: string | null }, others: readonly { on: string | null }[] = []) => ({ query: { on = '' } }: Asked) => others.find((other) => other.on === on) ?? one
const readAs = ({ body }: Asked): object => {
  const { at, entry: of, every } = body as { at?: string; entry?: string; every?: boolean }
  return at === '25:00' ? read.wrong : of && every ? read.every : at ? read.new : read.day
}
const brings = ({ body }: Asked) => ((body as { dry_run?: boolean }).dry_run ? brought : { ...brought, dry_run: false, ...undoneBy() })
export const SCHEDULED: Answers = {
  [SCHEDULE]: daysAsked,
  [`${SCHEDULE}/plan`]: plan, [`${SCHEDULE}/free`]: free, [`${SCHEDULE}/counts`]: counts, [`POST ${SCHEDULE}/read`]: readAs,
  [`${SCHEDULE}/${REVIEW}`]: whole(entry.series, [entry.day, entry.changed]),
  ...Object.fromEntries([entry.about, entry.whole, entry.personals].map((one) => [`${SCHEDULE}/${encodeURIComponent(one.id)}`, one])),
  [`POST ${SCHEDULE}/sent`]: brings, [`POST ${SCHEDULE}/import`]: brings,
  [`POST ${SCHEDULE}/create`]: () => ({ ...created, ...undoneBy() }), [`POST ${SCHEDULE}/${REVIEW}/update`]: () => ({ ...moved, ...undoneBy() }),
  [`POST ${SCHEDULE}/${REVIEW}/notes`]: () => ({ ...notes, ...undoneBy() }), [`POST ${SCHEDULE}/${REVIEW}/put-back`]: () => ({ ...putBack, ...undoneBy() }),
}
