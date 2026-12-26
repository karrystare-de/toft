// The day, in parts that are each asked for by themselves: a slow one holds up no other, and one that
// can't be read says so in its own place. A part that has not answered, or that failed, is never an
// empty one, and what it said before is shown with the moment it was so.
import { computed, type InjectionKey, onBeforeUnmount, provide, reactive, ref, type Ref, shallowRef, watch } from 'vue'
import { type Failure, get, inLevel, type Issue } from '../../api'
import { LONGEST_REST, usePoll } from '../../poll'
import { useKept } from '../../visits'
import type { Answer, Name, Parts } from './shapes'

/** Milliseconds until each is asked again. What reads every pipeline or backup may be minutes old. */
const EVERY: Record<Name, number> = { schedule: 30_000, tasks: 30_000, log: 30_000, running: 10_000, failures: 30_000, inbox: 60_000, pipelines: 300_000, backup: 600_000 }
const WHILE_RUNNING = 5000
const NOT_KNOWN = 15_000 // of a part that failed, or that lacks something: what kept it may be over
const SLOW = 1000 // ms: before that, what it said the last time needs no word
const TOO_OLD = 2 // times that it was to be asked: what stands is then no longer what is
/** What each is called inside a sentence. */
export const WORDS: Record<Name, string> = {
  schedule: 'schedule', tasks: 'tasks', log: 'daily log', running: 'running jobs', failures: 'failures', inbox: 'Inbox', pipelines: 'pipelines', backup: 'last backup',
}

export interface Part<N extends Name> {
  name: N
  /** What it said last, null before it said anything. */
  is: Parts[N] | null
  /** When that was so, and of which day. */
  at: string | null
  day: string | null
  week: number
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

function usePart<N extends Name>(level: string, name: N, got: (answer: Answer<N>) => void = () => undefined, usual = () => EVERY[name]): Part<N> {
  const isWhole = () => !said.value?.not_whole?.includes(name)
  const every = () => (failure.value || !isWhole() ? Math.min(usual(), NOT_KNOWN) : usual())
  const said = shallowRef<Answer<N> | null>(null)
  useKept(`the day: ${name}`, said)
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
  const { failure, warnings, now } = usePoll<Answer<N>>({
    ask: (signal) => {
      asks()
      return get(inLevel(level, 'today', name), {}, signal)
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
    get is(): Parts[N] | null { return (said.value?.[name] as Parts[N] | undefined) ?? null },
    get at() { return said.value?.at ?? null },
    get day() { return said.value?.day ?? null },
    get week() { return said.value?.week ?? 0 },
    get old() { return !!said.value && old.value },
    get whole() { return isWhole() },
    get notHere() { return !!said.value?.not_here?.includes(name) },
  }) as Part<N>
}

const NAMES = Object.keys(WORDS) as Name[]
interface OfDay { today: Ref<string>; saidBy: (name: Name) => Name | null }
export const DAY: InjectionKey<OfDay> = Symbol('the day that the cards are of')
/** The day of `level`. `today` is the day that the newest answer is of, one for all of it: once a part
 * answers with the next one, the others are asked again. */
export function useDay(level: string) {
  const running = shallowRef<string[]>([])
  const parts = {
    schedule: usePart(level, 'schedule'),
    tasks: usePart(level, 'tasks'),
    log: usePart(level, 'log'),
    running: usePart(level, 'running', ({ running: now }) => {
      const ids = now?.runs.map(({ run_id }) => run_id) ?? []
      const ended = running.value.some((id) => !ids.includes(id))
      running.value = ids
      if (ended) ask('failures', 'tasks', 'pipelines') // what came of it
    }, () => (running.value.length ? WHILE_RUNNING : EVERY.running)),
    failures: usePart(level, 'failures'),
    inbox: usePart(level, 'inbox'),
    pipelines: usePart(level, 'pipelines'),
    backup: usePart(level, 'backup'),
  }
  const newest = computed(() => Object.values(parts).reduce((one, other) => ((other.at ?? '') > (one.at ?? '') ? other : one)))
  const today = computed(() => newest.value.day ?? '')
  const week = computed(() => newest.value.week)
  watch(today, (now, was) => {
    if (was) for (const one of Object.values(parts)) if (one.is && one.day !== now) void one.now()
  }, { flush: 'sync' })
  function ask(...names: Name[]): Promise<unknown> {
    return Promise.all(names.map((name) => parts[name].now()))
  }
  /** The part before `name` that failed for the same reason: its card has said why. */
  function saidBy(name: Name): Name | null {
    const { failure } = parts[name]
    const before = NAMES.slice(0, NAMES.indexOf(name))
    return before.find((one) => failure && parts[one].failure?.code === failure.code && parts[one].failure?.message === failure.message) ?? null
  }
  provide(DAY, { today, saidBy })
  return { today, week, parts, ask }
}
