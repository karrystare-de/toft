// What a notice says of calls that ended while no page waited for them.
import type { Call } from './following'
import { labelOf } from './levels'
import type { Notice } from './notices'

const NAMED = 3 // of those that failed
const HOW: [string, string][] = [['success', 'well'], ['partial', 'in part'], ['cancelled', 'cancelled'], ['failed', 'failed']]

const nameOf = ({ operation, dry_run: dry }: Call) => (dry ? `The dry run of ${operation}` : operation)
const whereOf = ({ level }: Call, here: string | null) => (level === here ? '' : ` in ${labelOf(level)}`)
const why = ({ error }: Call, or = '') => (error ? `: ${error.message}` : or)

function one(call: Call, here: string | null): Pick<Notice, 'text' | 'hint' | 'failed'> {
  const what = `${nameOf(call)}${whereOf(call, here)}`
  switch (call.status) {
    case 'failed': return { text: `${what} failed${why(call, '.')}`, hint: call.error?.hint, failed: true }
    case 'cancelled': return { text: `${what} was cancelled.` }
    case 'partial': return { text: `${what} ended, but not all of it was done${why(call, '.')}`, hint: call.error?.hint ?? 'Its run says what was not.', failed: true }
    default: return { text: `${what} ended${call.dry_run ? '' : ' well'}.` }
  }
}

/** Several at once are one notice, which counts them and says why the first of them failed. */
export function endOf(calls: readonly Call[], here: string | null, open: (level: string | null, ...path: string[]) => unknown): Notice {
  const [first] = calls
  if (!first) return { text: '' }
  if (calls.length === 1) {
    const { level, run_id: run } = first
    return { ...one(first, here), act: run ? { label: 'Open its run', run: () => open(level, 'runs', run) } : undefined }
  }
  const counted = HOW.flatMap(([status, how]) => {
    const n = calls.filter((call) => call.status === status).length
    return n ? [`${n} ${how}`] : []
  })
  const levels = [...new Set(calls.map(({ level }) => level))]
  const [only] = levels
  const alone = levels.length === 1 && only !== undefined ? only : null
  const bad = calls.filter(({ status }) => status === 'failed' || status === 'partial')
  const named = bad.slice(0, NAMED).map((call) => `${nameOf(call)}${alone === null ? whereOf(call, null) : ''}${why(call, ' ended in part')}`.replace(/[.!?]?$/, '.'))
  const next = bad.find(({ run_id: run }) => run) ?? null
  return {
    text: `${calls.length} runs ended${alone !== null && alone !== here ? ` in ${labelOf(alone)}` : ''}: ${counted.join(', ')}.`,
    hint: [...named, bad.length > NAMED ? `And ${bad.length - NAMED} more.` : ''].filter(Boolean).join(' ') || null,
    failed: bad.length > 0,
    // of several levels there is no one list
    act: alone !== null ? { label: 'See them', run: () => open(alone, 'runs') }
      : next ? { label: 'Open the run that failed', run: () => open(next.level, 'runs', next.run_id ?? '') } : undefined,
  }
}
