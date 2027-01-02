// The day, in parts that are each asked for by themselves: a slow one holds up no other, and one that
// can't be read says so in its own place. A part that has not answered, or that failed, is never an
// empty one, and what it said before is shown with the moment it was so. The weekly review has its parts
// from here too (`usePart`, `PartCard.vue`).
import { computed, type InjectionKey, onBeforeUnmount, provide, reactive, ref, type Ref, shallowRef, watch } from 'vue'
import { type Failure, get, inLevel, type Issue, type Query } from '../../api'
import { LONGEST_REST, usePoll } from '../../poll'
import { useKept } from '../../visits'
import type { Answer, Name, Parts } from './shapes'

/** Milliseconds until each is asked again. What reads every pipeline or backup may be minutes old. */
const EVERY: Record<Name, number> = { schedule: 30_000, tasks: 30_000, log: 30_000, running: 10_000, failures: 30_000, inbox: 60_000, review: 30_000, pipelines: 300_000, backup: 600_000 }
const WHILE_RUNNING = 5000
const NOT_KNOWN = 15_000 // of a part that failed, or that lacks something: what kept it may be over
const SLOW = 1000 // ms: before that, what it said the last time needs no word
const TOO_OLD = 2 // times that it was to be asked: what stands is then no longer what is
/** What each is called inside a sentence. */
export const WORDS: Record<Name, string> = {
  schedule: 'schedule', tasks: 'tasks', log: 'daily log', running: 'running jobs', failures: 'failures', inbox: 'Inbox', review: 'weekly review', pipelines: 'pipelines', backup: 'last backup',
}

/** What an answer says besides its one part: when it was so, by whose day. */
interface Told { at: string; day: string; not_here?: string[]; not_whole?: string[] }
export interface PartOf<N extends string, Is, A extends Told = Told> {
  name: N
  /** What it said last, null before it said anything. */
  is: Is | null
  /** That answer whole. */
  told: A | null
  /** When that was so, and of which day. */
  at: string | null
  day: string | null
  failure: Failure | null
  warnings: Issue[]
  /** Whether what shows is from before: from another visit to the page, or older than two of its polls,
   * and there is no answer yet. */
  old: boolean
  /** Whether all of it could be read: else there may be more, as a warning says. */
  whole: boolean
  /** This toft has nothing that knows of it. */
  notHere: boolean
  now: () => Promise<void>
}
export type Part<N extends Name> = PartOf<N, Parts[N], Answer<N>>

/** The part `name` of what `path` answers for, kept as `kept` for who comes back to the page. `soon`: when it
 * is asked again at the latest while it failed or lacks something. `having`: what it is asked with, by what it
 * said last. */
export function usePart<N extends string, Is, A extends Told & { [name in N]?: Is }>(
  name: N, path: string, kept: string, usual: (part: { is: Is | null }) => number, got: (answer: A) => void = () => undefined,
  soon: (part: { is: Is | null }) => number = () => NOT_KNOWN, having: (is: Is | null) => Query = () => ({}),
): PartOf<N, Is, A> {
  const isWhole = () => !said.value?.not_whole?.includes(name)
  const is = (): Is | null => said.value?.[name] ?? null
  const every = () => (failure.value || !isWhole() ? Math.min(usual({ is: is() }), soon({ is: is() })) : usual({ is: is() }))
  const said = shallowRef<A | null>(null)
  useKept(kept, said)
  const old = ref(false)
  let came: number | undefined // when this page had its last answer
  let timer: number | undefined // from the first question after it
  function asks(): void {
    if (timer !== undefined) return
    const age = came === undefined ? Infinity : Date.now() - came
    const most = TOO_OLD * Math.max(every(), Math.min(age, LONGEST_REST)) // a slow one rests longer
    timer = window.setTimeout(() => { old.value = true }, Math.max(SLOW, most - age))
  }
  function has(): void {
    clearTimeout(timer)
    timer = undefined
    came = Date.now()
    old.value = false
  }
  onBeforeUnmount(() => clearTimeout(timer))
  const { failure, warnings, now } = usePoll<A>({
    ask: (signal) => {
      asks()
      return get(path, having(is()), signal)
    },
    got: (answer) => {
      said.value = answer
      has()
      got(answer)
    },
    every,
    own: 'all',
  })
  return reactive({
    name, failure, warnings, now,
    get is() { return is() },
    get told() { return said.value },
    get at() { return said.value?.at ?? null },
    get day() { return said.value?.day ?? null },
    get old() { return !!said.value && old.value },
    get whole() { return isWhole() },
    get notHere() { return !!said.value?.not_here?.includes(name) },
  }) as PartOf<N, Is, A>
}

/** What the cards of a page share. `words`: what each part is called inside a sentence. `today`: the day
 * that the newest answer is of. `saidBy`: the part before one that failed for the same reason, so its card
 * has said why. `warningsOf`: what a part says besides, but for what the card of one before it says. */
interface OfPage { today: Ref<string>; words: Record<string, string>; saidBy: (name: string) => string | null; warningsOf: (name: string) => Issue[] }
export const DAY: InjectionKey<OfPage> = Symbol('the day that the cards are of')
/** Have the cards of a page share what its parts say; gives the day that the newest answer is of. */
export function useCards(parts: Record<string, PartOf<string, unknown>>, words: Record<string, string>) {
  const newest = computed(() => Object.values(parts).reduce((one, other) => ((other.at ?? '') > (one.at ?? '') ? other : one)))
  const today = computed(() => newest.value.day ?? '')
  function saidBy(name: string): string | null {
    const failure = parts[name]?.failure
    const names = Object.keys(parts)
    return names.slice(0, names.indexOf(name)).find((one) => failure && parts[one]?.failure?.code === failure.code && parts[one].failure.message === failure.message) ?? null
  }
  function warningsOf(name: string): Issue[] {
    const names = Object.keys(parts)
    const before = names.slice(0, names.indexOf(name)).flatMap((one) => parts[one]?.warnings ?? [])
    return (parts[name]?.warnings ?? []).filter(({ code, message }) => !before.some((one) => one.code === code && one.message === message))
  }
  provide(DAY, { today, words, saidBy, warningsOf })
  return { newest, today }
}

/** The day of `level`. `today` is the day that the newest answer is of, one for all of it: once a part
 * answers with the next one, the others are asked again. */
export function useDay(level: string) {
  const running = shallowRef<string[]>([])
  const of = <N extends Name>(name: N, got?: (answer: Answer<N>) => void, every = () => EVERY[name], having?: (is: Parts[N] | null) => Query): Part<N> =>
    usePart<N, Parts[N], Answer<N>>(name, inLevel(level, 'today', name), `the day: ${name}`, every, got, undefined, having)
  const parts = {
    schedule: of('schedule'),
    tasks: of('tasks'),
    log: of('log'),
    running: of('running', ({ running: now }) => {
      const ids = now?.runs.map(({ run_id }) => run_id) ?? []
      const ended = running.value.some((id) => !ids.includes(id))
      running.value = ids
      if (ended) ask('failures', 'tasks', 'pipelines') // what came of it
    }, () => (running.value.length ? WHILE_RUNNING : EVERY.running)),
    // the look at them ends a time away: what it began with stays as long as the page does
    failures: of('failures', undefined, undefined, (is) => ({ back_to: is?.back_to })),
    inbox: of('inbox'),
    review: of('review'),
    pipelines: of('pipelines'),
    backup: of('backup'),
  }
  const { newest, today } = useCards(parts, WORDS)
  const week = computed(() => (newest.value.told as { week?: number } | null)?.week ?? 0)
  watch(today, (now, was) => {
    if (was) for (const one of Object.values(parts)) if (one.is && one.day !== now) void one.now()
  }, { flush: 'sync' })
  function ask(...names: Name[]): Promise<unknown> {
    return Promise.all(names.map((name) => parts[name].now()))
  }
  return { today, week, parts, ask }
}
