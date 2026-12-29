// The form of a new pipeline: what is known of its answers (`pipeline.new_look`), asked for once
// they have rested; having it made; and whether the page is to open it, which is in the page's
// memory alone.
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { type Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import { isNotRun, pauseAfter } from '../../sending'
import type { Begun, Started } from '../search/form'
import { followAt } from '../search/started'

export const ANSWERS = ['name', 'query', 'profile', 'scope', 'file', 'table'] as const
export type Param = typeof ANSWERS[number]
export type Given = Partial<Record<Param, string>>
/** What a source is of, and the params that say which. */
export const FROM = { query: ['query', 'profile'], file: ['scope', 'file'] } as const satisfies Record<string, readonly Param[]>
export type Source = keyof typeof FROM
/** Why an answer won't do, and names that would. */
export interface Problem extends Issue { param: Param; use: string[] }
export interface Look {
  problems: Problem[]
  /** What the query answers, and what the profile connects to. */
  about: string | null
  platform: string | null
  environment: string | null
  production: boolean
  /** The binds of the query, which get their values in the notebook. */
  binds: string[]
  bytes: number | null
  /** The table that follows from the name, which is looked at while none is given. */
  follows: string | null
  there: boolean | null
  rows: number | null
  written_by: string[]
  /** The command that does the same; null when no words of a terminal do. */
  command: string | null
}
export interface Made { name: string; notebook: string; table: string }

const RESTED = 300 // ms
const TRIES = 3 // of a request whose answer does not come

type Asked = Given & { once: string; draft?: object }
/** Have it made, and give how that ended. `away` is told why nothing is heard for now, and null once it is. */
export async function makeIt(level: string, body: Asked, away: (why: Failure | null) => void): Promise<Started> {
  const started = (await start(level, body)).started ?? ''
  return followAt<Started>(inLevel(level, 'started', started), started, ({ ended }) => ended, { told: away })
}

/** The same `once` finds what an earlier request started, so one whose answer was lost is sent again. */
async function start(level: string, body: Asked): Promise<Begun> {
  for (let tries = 1; ; tries += 1) {
    try {
      return await post<Begun>(inLevel(level, 'pipelines', 'new'), body)
    } catch (error) {
      if (tries === TRIES || !isNotRun(failureOf(error))) throw error
      await new Promise((later) => setTimeout(later, pauseAfter(tries)))
    }
  }
}

/** What is known of the answers `given` in a form that `reads` a query or a file; with `whole`, what
 * is missing in them too. */
export function useLook(level: () => string, given: () => Given, reads: () => Source, whole: () => boolean) {
  const seen = shallowRef<{ of: Given; said: Look } | null>(null)
  const unread = shallowRef<Failure | null>(null)
  let asking: AbortController | undefined
  let rests: number | undefined
  /** Look at the answers there are now. */
  async function look(signal?: AbortSignal): Promise<Look> {
    const of = given()
    const said = await get<Look>(inLevel(level(), 'pipelines', 'new'), { ...of, reads: reads(), ...(whole() ? { whole: 'yes' } : {}) }, signal)
    if (!signal?.aborted) seen.value = { of, said }
    return said
  }
  const leave = () => {
    clearTimeout(rests)
    asking?.abort()
  }
  watch(() => JSON.stringify([level(), given(), reads(), whole()]), () => {
    leave()
    const { signal } = (asking = new AbortController())
    rests = window.setTimeout(async () => {
      try {
        await look(signal)
        unread.value = null
      } catch (error) {
        if (!signal.aborted) unread.value = failureOf(error)
      }
    }, seen.value ? RESTED : 0)
  }, { immediate: true })
  onBeforeUnmount(leave)
  /** Whether what shows is said of the answer that `param` has now. */
  const isOf = (param: Param) => !!seen.value && seen.value.of[param] === given()[param]
  return { look, unread, isOf, said: computed(() => seen.value?.said ?? null) }
}

const opens = ref<string | null>(null)
/** The Pipelines page of `level` opens the form as it is shown next. */
export const openNext = (level: string): void => { opens.value = level }
export function isToOpen(level: string): boolean {
  const is = opens.value === level
  opens.value = null
  return is
}
