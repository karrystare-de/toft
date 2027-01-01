// A run of a box of SQL, as the pages with one begin it: a query's and the Scratch page. The binds of
// what would run are known first, and it is still what was pressed; production may be asked about; and
// why nothing began is told where its reader is.
import { nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import { failureOf, type Issue, post } from '../../api'
import { bindIn } from '../../editor/sqlwords'
import { asJson, saidOf, type Sent as Bind } from './binds'
import { type Everything, useRows } from './rows'
import type { BegunRows } from './shapes'

/** What the binds are asked for of. While they can't be told it keeps those of the one before, when
 * that was the same (`which`), else it has `none`. */
interface Asking { at: string; body: { sql: string; profile?: string | null; engine?: string }; which?: string; none: string[] }
interface Known { of: string; sql: string; which: string | undefined; binds: string[]; issue: Issue | null }
/** A question that stands before a run: `again` is the yes to it. */
interface Question { on: string; said: string; holds: number; again: () => void }

interface Sending {
  path: string[]
  body: object
  /** What to say over its rows. */
  ran: Parameters<ReturnType<typeof useRows>['start']>[2]
  placed: (issue: Issue) => Issue
  /** The profile that a question is about, and what a yes to it does. */
  on: string
  again: (asked: string[]) => void
}

/** The call that writes every row that `sql` gives on `profile`, or over the lakes (null), which is said as `on`. */
export const everyRow = (sql: string, profile: string | null, engine: string, binds: Bind[], file: string, on: string): Everything => ({
  operation: profile === null ? 'dataset.download' : 'db.download',
  sent: { ...(profile === null ? {} : { profile }), sql, ...(binds.length ? { binds: asJson(binds) } : {}) }, file,
  sql, on, values: binds.map((one) => [bindIn(engine, one.name), saidOf(one)]),
})

/** `left` is told when its reader leaves the page and a cursor was open; `asking` says whose binds are
 * asked for now, or null when they are known. */
export function useRun(level: () => string, left: () => void, asking: () => Asking | null) {
  const { start, ...cursor } = useRows(level, left)
  const failed = shallowRef<Issue | null>(null)
  const problems = shallowRef<BegunRows['problems']>([])
  const asks = shallowRef<Question | null>(null)
  const starting = ref(false)
  let here = true
  let pause: number | undefined
  onBeforeUnmount(() => {
    here = false
    clearTimeout(pause)
  })

  const known = shallowRef<Known | null>(null)
  const isOf = () => {
    const now = asking()
    return now && JSON.stringify([now.at, now.body])
  }
  async function ask(): Promise<void> {
    clearTimeout(pause)
    const [now, of, was] = [asking(), isOf(), known.value]
    if (!now || !of || was?.of === of) return
    const { at, body, which, none } = now
    const answer: Known = { of, sql: body.sql, which, binds: was && was.which === which ? was.binds : none, issue: null }
    try {
      answer.binds = (await post<{ binds: string[] }>(at, body)).binds
    } catch (error) {
      answer.issue = failureOf(error)
    }
    if (isOf() === of) known.value = answer
  }
  /** The same once its reader pauses. */
  function askSoon(): void {
    clearTimeout(pause)
    pause = window.setTimeout(() => void ask(), 300)
  }
  /** Whether what was pressed can run now: its binds are asked for, each has a field, and it is what it
   * was, or `isSame` says so all the same. `refusal`: why nothing can. */
  async function ready(refusal: Issue | null, isSame = () => false): Promise<boolean> {
    failed.value = refusal
    problems.value = []
    if (refusal) return false
    const of = isOf()
    if (known.value?.issue) known.value = { ...known.value, of: '' } // it may have been the console
    await ask()
    await nextTick()
    if (!here) return false
    if (isOf() === of || isSame()) return true
    failed.value = {
      code: 'TEXT_CHANGED', message: 'the text, or what it runs on, changed while its binds were asked for, and nothing ran',
      hint: 'Run it again: what shows now is what runs.',
    }
    return false
  }

  /** One at a time: of two that were started at once nobody knows whose rows show. */
  async function alone(work: () => Promise<void>): Promise<void> {
    if (starting.value) return
    starting.value = true
    try {
      await work()
    } finally {
      starting.value = false
    }
  }
  /** Send it, and say what keeps it from starting. What the console answered; null when it refused. */
  async function send({ path, body, ran, placed, on, again }: Sending): Promise<Omit<BegunRows, 'started'> | null> {
    failed.value = asks.value = null
    try {
      const begun = await start(path, { ...body, once: crypto.randomUUID() }, ran)
      problems.value = begun.problems
      if (begun.asks.length) asks.value = { on, said: begun.asks.join(' '), holds: begun.yes?.holds_s ?? 0, again: () => { again(begun.asks) } }
      return begun
    } catch (error) {
      failed.value = placed(failureOf(error))
      return null
    }
  }
  return { ...cursor, failed, problems, asks, starting, known, ask, askSoon, ready, alone, send }
}
