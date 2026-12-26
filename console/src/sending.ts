// What each keeper of a typed text does alike, of a document's (`screens/documents/keeper.ts`) and
// of a query's (`screens/queries/keeper.ts`): how long it waits for an answer, when it tries again,
// and what goes to the server as the browser's page closes.
import { shallowReactive } from 'vue'
import { Failure, failureOf, isAwayNow, type Issue, post } from './api'
import { isSure, staySure } from './recognise'

const RESTS = [1000, 2000, 4000, 8000, 15_000] // between the tries of one that fails
const LONG = 10_000 // without an answer: the page says so
const GIVEN_UP = 60_000 // more than the console waits for a busy level
const AT_CLOSE = 60_000 // bytes of all that is sent: a browser lets 64 KiB outlive its page

/** What says that nothing was run, or maybe not: it is asked for again. */
const NOT_RUN = new Set(['CONSOLE_STOPPING', 'CONSOLE_BUSY', 'LEVEL_BUSY', 'CATALOG_BUSY', 'LEVEL_BEING_RESTORED', 'NOT_ANSWERED', 'UNREADABLE_ANSWER'])
export const isNotRun = (why: Issue): boolean => isAwayNow(why) || NOT_RUN.has(why.code)

const NOT_ANSWERED: Issue = {
  code: 'NOT_ANSWERED',
  message: 'the console takes long to answer',
  hint: 'Your text stays here and is sent again. If this stays, look at the terminal toft console runs in.',
}

/** How long to wait after as many `tries` that failed. */
export const pauseAfter = (tries: number): number => RESTS[Math.min(Math.max(tries, 1), RESTS.length) - 1] as number

/** Do `ask`, but not for ever. `long` hears why nothing is kept yet while no answer comes. */
export async function inTime<T>(ask: (signal: AbortSignal) => Promise<T>, long: (why: Failure) => void, stop = new AbortController()): Promise<T> {
  const said = window.setTimeout(() => long(new Failure(NOT_ANSWERED)), LONG)
  const end = window.setTimeout(() => stop.abort(), GIVEN_UP)
  try {
    return await ask(stop.signal)
  } catch (error) {
    throw stop.signal.aborted ? new Failure(NOT_ANSWERED) : failureOf(error)
  } finally {
    clearTimeout(said)
    clearTimeout(end)
  }
}

/** One with a text that may not be kept when the browser's page closes. */
export interface Closing {
  /** The route that takes the text of a page that closed. */
  leftAt: () => string
  /** What to send as the browser's page closes: null when nothing is to be kept; and whether all
   * of it would come through. */
  closing: (room: number) => { body: object | null; safe: boolean }
  /** `body` was sent, and nobody will say how that went. */
  closed: () => void
  /** Whether something typed is not sent yet. */
  waits: () => boolean
  /** Whether it has a text that the server did not take, or that is one of two. */
  fails: () => boolean
  /** Whether that was the last that was typed or sent here. */
  told: () => boolean
  /** Try again now. */
  again: () => Promise<void>
  /** The page is hidden, and may never be shown again: send what waits. */
  hurry: () => void
  /** It is seen again: try what failed once more, but for what would be refused again. */
  goOn: () => void
}
const all = shallowReactive(new Set<Closing>())
/** Whether a text is on this page only, and not just for a moment. */
export const someFail = (): boolean => [...all].some((one) => one.fails())
export const bytesOf = (body: object): number => new TextEncoder().encode(JSON.stringify(body)).length

/** The browser's page closes. All is sent at `beforeunload`, when it can still ask to stay: Edge
 * ends a page that goes to another site without a `pagehide` now and then. At `pagehide` goes what
 * was typed since, or all when nothing came before it. */
export function leaveAll(event: Event): void {
  const goes = event.type === 'pagehide'
  let room = AT_CLOSE
  for (const one of all) {
    const { body, safe: comes } = one.closing(room)
    const isKnown = isSure() // no time to ask who is there: nothing goes to one who may be another
    const safe = comes && (isKnown || !one.waits())
    if (body && isKnown && !(goes && one.told())) {
      room -= bytesOf(body)
      post(one.leftAt(), body, { keepalive: true }).catch(() => {})
      one.closed()
    }
    if (goes || safe) continue
    event.preventDefault()
    one.again().catch(() => {}) // while the browser asks
  }
}
const BEAT = 700 // ms: while something waits, the console proves itself so often that a page can close any moment
let beating: number | undefined
const beat = () => { if ([...all].some((one) => one.waits())) staySure() }
/** The page is hidden or seen again: the reader comes back from the tab of the console's link, say. */
const turned = () => { for (const one of all) (document.hidden ? one.hurry : one.goOn)() }

/** Have what `one` has sent when the page closes, or no more. */
export function atClose(one: Closing, on: boolean): void {
  const had = all.size
  if (on) all.add(one)
  else all.delete(one)
  if (!had === !all.size) return
  clearInterval(beating)
  if (on) beating = window.setInterval(beat, BEAT)
  const change = on ? 'addEventListener' : 'removeEventListener'
  window[change]('beforeunload', leaveAll) // only while there is one: it keeps a page out of the browser's memory
  window[change]('pagehide', leaveAll)
  document[change]('visibilitychange', turned)
}
