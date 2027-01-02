// What a notice says of calls that ended while no page waited for them. What went wrong is told in
// the level it went wrong in: its words may name what that level alone may show, so that another
// level's page, and Global, have the way to the run in place of them.
import type { Call } from './following'
import { labelOf } from './levels'
import type { Notice } from './notices'
import { number } from './text'

export const NAMED = 3 // of those that failed
const HOW: [string, string][] = [['success', 'well'], ['partial', 'in part'], ['cancelled', 'cancelled'], ['failed', 'failed']]
type Said = Pick<Notice, 'text' | 'hint' | 'failed'>
/** What its notice says, which is made anew for each level (`following.ts`). */
export type End = Omit<Notice, 'on'>

const nameOf = ({ operation, dry_run: dry }: Call) => (dry ? `The dry run of ${operation}` : operation)

/** A call that ended, with what was asked about it besides. `zip`: the kit that it made one of, and what its
 * own notice says. */
export type Ended = Call & { zip?: { kit: string; says: (here: string | null) => End } | null }
/** A kit as a zip: the page that asked for it would have had the browser save it, and is gone. */
export const isZip = ({ operation, status }: Call) => operation === 'toolkit.zip' && status === 'success'

function one(call: Ended, here: string | null): Said {
  const mine = call.level === here
  const what = `${nameOf(call)}${mine ? '' : ` in ${labelOf(call.level)}`}`
  if (isZip(call)) return { text: `A zip of a kit is made${mine ? '' : ` in ${labelOf(call.level)}`}.`, hint: 'toft keeps it for 7 days: Tools has it, under its list.' }
  const { message, hint, code } = call.error ?? {}
  const known = mine && message !== undefined
  // one that was refused before history had its run has nothing but the code
  const why = known ? `: ${message}` : code && !call.run_id ? ` (${code}).` : '.'
  const instead = known ? hint : call.run_id && 'Its run says why.'
  switch (call.status) {
    case 'failed': return { text: `${what} failed${why}`, hint: instead, failed: true }
    case 'cancelled': return { text: `${what} was cancelled.` }
    case 'partial': return { text: `${what} ended, but not all of it was done${why}`, hint: known ? hint : 'Its run says what was not.', failed: true }
    default: return { text: `${what} ended${call.dry_run ? '' : ' well'}.` }
  }
}

/** Several at once are one notice, which counts them and names the first of those that failed. */
export function endOf(calls: readonly Ended[], here: string | null, open: (level: string | null, ...path: string[]) => unknown): End {
  const [first] = calls
  if (!first) return { text: '' }
  if (calls.length === 1) {
    const { level, run_id: run, zip } = first
    if (zip) return zip.says(here)
    if (isZip(first)) return { ...one(first, here), act: { label: 'To the zips', run: () => open(level, 'tools') } }
    return { ...one(first, here), act: run ? { label: 'Open its run', run: () => open(level, 'runs', run) } : undefined }
  }
  const counted = HOW.flatMap(([status, how]) => {
    const n = calls.filter((call) => call.status === status).length
    return n ? [`${n} ${how}`] : []
  })
  const alone = calls.every(({ level }) => level === first.level) ? first.level : null
  const bad = calls.filter(({ status }) => status === 'failed' || status === 'partial')
  const named = bad.slice(0, NAMED).map((call) => one(call, here).text.replace(/[.!?]?$/, '.'))
  const next = bad.find(({ run_id: run }) => run)
  const kits = calls.flatMap(({ level, zip }) => (zip ? [`Tools${level === here ? '' : ` of ${labelOf(level)}`} has the zip of ${zip.kit}.`] : []))
  return {
    text: `${number(calls.length)} runs ended${alone !== null && alone !== here ? ` in ${labelOf(alone)}` : ''}: ${counted.join(', ')}.`,
    hint: [...named, bad.length > NAMED ? `And ${bad.length - NAMED} more.` : '', ...kits].filter(Boolean).join(' ') || null,
    failed: bad.length > 0,
    // of several levels there is no one list
    act: alone !== null ? { label: 'See them', run: () => open(alone, 'runs') }
      : next ? { label: 'Open the run that failed', run: () => open(next.level, 'runs', next.run_id ?? '') } : undefined,
  }
}
