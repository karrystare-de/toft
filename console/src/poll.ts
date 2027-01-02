import { onBeforeUnmount, onMounted, shallowReactive, shallowRef, watch } from 'vue'
import { type Failure, failureOf, type Issue, onUnsure, warningsOf } from './api'
import { failedFrom, NAMES_NOTHING, type On } from './notices'

const AFTER_FAILURE = 5000 // ms, at least
const REST = 10 // a question that takes a second is asked every ten: at most a tenth of the time
export const LONGEST_REST = 15_000 // the time it took may be its wait behind another call
const REST_WHEN_SOON = 3000

const BETWEEN_LOOKS = 100 // ms between two looks at the lakes' tables, each of which takes the server up to 300
/** Until the next one, or until nobody wants it any more. */
export const untilNextLook = (signal: AbortSignal) => new Promise<void>((done) => {
  const timer = window.setTimeout(done, BETWEEN_LOOKS)
  signal.addEventListener('abort', () => { clearTimeout(timer); done() }, { once: true })
})

interface Poll<T> {
  ask: (signal: AbortSignal) => Promise<T>
  got: (answer: T) => void
  /** Milliseconds until it is asked again; null: not until something changes. */
  every: () => number | null
  /** Ask it again whenever the page is shown again, whatever `every` says. */
  whenShown?: boolean
  /** Whether the server works on what it asks for, beside the question: it then rests no long time
   * after an answer that took one, such as the first of a level. */
  soon?: () => boolean
  /** What to wait for before it is asked, such as its turn: that is no work of the server's. */
  turn?: () => Promise<void> | undefined
  /** What the question depends on: it is asked again at once when this changes, and what was
   * asked before is dropped. */
  key?: () => unknown
  /** What the component shows itself, where the reader is: its failure, or its warnings too (a
   * dialog covers the page). The shell shows the rest. */
  own?: 'failure' | 'all'
}

/** Every poll on the page that got no answer the last time, by itself. The shell shows them all,
 * once (`shell/NotAnswered.vue`): a component needn't, and none fails unseen. */
export const failing = shallowReactive(new Map<object, Failing>())
export interface Failing {
  failure: Failure
  /** Its words on the pages of other levels, for what stays when its page is left and names a thing of its level
   * (`awayFrom`, as a notice has them), and for what a page asks of another level than its own. */
  on: On
  /** Ask it again; none for what the server refused, as it would refuse it again. */
  now?: () => Promise<void>
  /** What was typed and is on this page only, while no page shows it. */
  typed?: Unkept
}
export interface Unkept {
  level: string; name: string
  text: () => string
  /** Let it go; what has it again. */
  letGo: () => () => Promise<void>
}

/** Those whose component shows its failure itself (`own`), where asking again may get an answer. The
 * shell says nothing of them again, and has the one way to ask them all. */
export const failingHere = shallowReactive(new Map<object, Omit<Failing, 'on' | 'typed'>>())

/** What the answers on the page said besides, by poll: shown the same way (`shell/LeftOut.vue`). */
export const warned = shallowReactive(new Map<object, Issue[]>())

/** A page may ask another level than its own, as Personal's queue from a tenant's: why is said in that one. */
const onOf = ({ level }: Failure): On => (level ? failedFrom(level, 'something that this page asks got no answer.') : NAMES_NOTHING)

const polls = new Map<object, () => Promise<void>>() // those that ask again by themselves
/** Ask all that the page asks again by itself, now: something changed that the page did not do. */
export const askAgain = (): void => { for (const now of [...polls.values()]) void now() }
onUnsure(askAgain)

/** Ask the server now and again while the component is on the page: never twice at once, and
 * not while nobody sees the page. */
export function usePoll<T>({ ask, got, every, whenShown, soon, turn, key, own }: Poll<T>) {
  const failure = shallowRef<Failure | null>(null)
  const warnings = shallowRef<Issue[]>([])
  let timer: number | undefined
  let asked: AbortController | undefined
  let going = false // it is asked right now, or waits for its turn
  let rests = 0 // until when, after an answer that took long
  let answered = -Infinity
  let due = false // it was time while the page was hidden
  let left = false // a call that ends later may still ask for what there is now: nobody sees it
  const me = {}

  async function now(): Promise<void> {
    if (left) return
    clearTimeout(timer)
    asked?.abort()
    due = false
    const mine = (asked = new AbortController())
    going = true
    const wait = turn?.()
    if (wait) await wait
    if (mine.signal.aborted) return // it was asked something else, or left
    const began = performance.now()
    let error: Failure | null = null
    try {
      const answer = await ask(mine.signal)
      if (mine.signal.aborted) return
      got(answer)
      if (mine.signal.aborted) return // it asked something else at once
      warnings.value = warningsOf(mine.signal)
      if (warnings.value.length && own !== 'all') warned.set(me, warnings.value)
      else warned.delete(me)
    } catch (thrown) {
      if (mine.signal.aborted) return
      error = failureOf(thrown)
    }
    going = false
    answered = error ? -Infinity : performance.now()
    failure.value = error
    if (error && !own) failing.set(me, { failure: error, on: onOf(error), now: error.passing ? now : undefined })
    else failing.delete(me)
    if (error?.passing && own) failingHere.set(me, { failure: error, now })
    else failingHere.delete(me)
    // a level that said it was busy did no work for the question, and may be free any moment
    const work = error?.code === 'LEVEL_BUSY' ? 0 : REST * (performance.now() - began)
    rests = performance.now() + Math.max(Math.min(work, soon?.() ? REST_WHEN_SOON : LONGEST_REST), error ? AFTER_FAILURE : 0)
    plan()
  }
  /** Ask again when `every` says, which may be sooner by now, or anew; at once when the last answer is
   * older than `old`. What is asked already is answered first, and it rests after that. */
  function plan(old = Infinity): void {
    if (going || left) return
    if (performance.now() - answered > old) return void now()
    clearTimeout(timer)
    const next = every()
    if (next === null) return
    timer = window.setTimeout(() => {
      if (every() === null) return // it was put off meanwhile
      if (document.hidden) due = true
      else void now()
    }, Math.max(next, rests - performance.now()))
  }
  const seen = () => {
    if (!document.hidden && (due || whenShown)) void now()
  }

  if (key) {
    watch(key, () => void now())
  }
  onMounted(() => {
    document.addEventListener('visibilitychange', seen)
    polls.set(me, async () => { if (whenShown || every() !== null) await now() })
    void now()
  })
  onBeforeUnmount(() => {
    left = true
    document.removeEventListener('visibilitychange', seen)
    clearTimeout(timer)
    asked?.abort()
    failing.delete(me)
    failingHere.delete(me)
    warned.delete(me)
    polls.delete(me)
  })
  return { failure, warnings, now, plan }
}
