// What the page asks of the console's server. The cookie the browser holds is sent by itself;
// the page never reads the token. No answer is believed that is not of this page's own console, and
// nothing is sent to anybody else (`recognise.ts`).
import { ref } from 'vue'
import { isPassing, isSure, isThere, lost, PROOF, question, sure, Unknown } from './recognise'

export interface Issue {
  code: string
  message: string
  hint?: string | null
  /** Of a change that is not taken back: whether it can't be any more. The server says which of its
   * refusals are such an end; after any other one it can be tried again. */
  over?: boolean
  /** Where in the text it was given, such as SQL, the words are that it is about: both from 1, and
   * the column and how many they are in characters, line ends too. */
  at?: { line: number; column: number; length: number } | null
}
export type Query = Record<string, string | number | boolean | null | undefined>

/** Why something was not done, in the server's words: what happened, and how to fix it. */
export class Failure extends Error implements Issue {
  readonly code: string
  readonly hint: string | null
  readonly over: boolean
  readonly at: Issue['at']

  constructor({ code, message, hint, over, at }: Issue) {
    super(message)
    this.code = code
    this.hint = hint ?? null
    this.over = over ?? false
    this.at = at ?? null
  }
}

const AGAIN = 'Start it again with toft console (or run.bat, run.sh), and open its link in this browser: '
/** What to do about a console that is gone: a tab at its usual address goes on. */
const reopen = (): string => AGAIN + (isPassing.value
  ? 'it answers at another address then, so copy to that page what is typed here and not kept yet.'
  : 'this page then goes on, and sends what is typed here and not kept yet.')
const STOPPED = (): Issue => ({ code: 'CONSOLE_STOPPED', message: 'the console does not answer', hint: reopen() })
const STRANGER = (): Issue => ({
  code: 'NOT_THE_CONSOLE',
  message: 'the console does not answer: another program does at its address, or a console of another home',
  hint: `Nothing you typed was sent there. Stop that one, and don't open its page. ${reopen()}`,
})
/** The console was started again, and knows no browser yet. */
const NOT_LET_IN: Issue = {
  code: 'NO_TOKEN',
  message: 'the console was started again, and this browser is not let in yet',
  hint: 'Open the newest link of the terminal toft console runs in, in this browser: this page then goes on, and sends what is typed here and not kept yet.',
}
export const UNREADABLE: Issue = {
  code: 'UNREADABLE_ANSWER',
  message: 'the console answered with something this page cannot read',
  hint: 'Reload the page: it may be older than the console.',
}

/** Whether the console is away: this page goes on once it is back. */
const AWAY = new Set(['CONSOLE_STOPPED', 'NOT_THE_CONSOLE', 'NO_TOKEN'])
export const isAwayNow = (why: Issue | null | undefined): boolean => !!why && AWAY.has(why.code)
/** That in a few words, for a line that says whether something is kept. */
export const awayIn = (why: Issue): string =>
  (why.code === 'NO_TOKEN' ? 'The console was started again, and waits for its link' : 'The console does not answer')

export const failureOf = (error: unknown): Failure =>
  error instanceof Failure
    ? error
    : new Failure({
        code: 'PAGE_FAILED',
        message: 'a part of this page could not be shown',
        hint: 'Reload the page, but first copy what you typed that is not saved yet. If it stays, it is a bug in toft: report it with what you did.',
      })

/** The address of something in a level: `inLevel('acme', 'runs', id)`. */
export const inLevel = (level: string, ...path: string[]): string =>
  ['/api/levels', ...[level, ...path].map(encodeURIComponent)].join('/')

/** What answers said besides, by the signal they were asked with: a level that can't be read
 * leaves its rows out, and only this says so. `usePoll` has the shell show it. */
const besides = new WeakMap<AbortSignal, Issue[]>()
export const warningsOf = (signal: AbortSignal): Issue[] => besides.get(signal) ?? []
export const warningsIn = (answer: unknown): Issue[] => (answer as { warnings?: Issue[] } | null | undefined)?.warnings ?? []
/** Each of `issues` once: several questions of a page say the same. */
export const once = <I extends Issue>(issues: readonly I[]): I[] =>
  [...new Map(issues.map((issue) => [`${issue.code} ${issue.message}`, issue])).values()]

/** Read something. It never makes a run. */
export function get<T>(path: string, query: Query = {}, signal?: AbortSignal): Promise<T> {
  const given = Object.entries(query).filter(([, v]) => v !== null && v !== undefined && v !== '')
  const asked = new URLSearchParams(given.map(([k, v]) => [k, String(v)])).toString()
  return ask<T>(asked ? `${path}?${asked}` : path, { signal })
}

/** Change something, or start a job: a recorded run of the level. `how` it is sent: until a
 * signal, or so that it outlives the page (`keepalive`): that goes at once, or not at all. */
export function post<T>(path: string, body: object = {}, how: Pick<RequestInit, 'signal' | 'keepalive'> = {}): Promise<T> {
  const answer = ask<T>(path, {
    ...how,
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return how.signal ? answer : sending(answer) // one that can be given up changes nothing
}

// -- what is on its way to change something ------------------------------------------------------

const sent = new Set<Promise<unknown>>()
/** Count `work` among what is being sent, until it is over: Ctrl+Z is for what comes of it. */
export function sending<T>(work: Promise<T>): Promise<T> {
  const over = () => sent.delete(work)
  sent.add(work)
  work.then(over, over)
  return work
}
export const isSending = (): boolean => sent.size > 0
/** For a test: a page that starts anew has sent nothing. */
export const forgetSent = (): void => sent.clear()
/** Wait until nothing is on its way any more: false when that takes longer than `most` ms. */
export async function allSent(most: number): Promise<boolean> {
  let timer: number | undefined
  const late = new Promise<false>((over) => { timer = window.setTimeout(() => over(false), most) })
  const all = async () => {
    while (sent.size) {
      await Promise.allSettled([...sent])
      await new Promise((over) => setTimeout(over)) // what follows an answer may send more
    }
    return true
  }
  return Promise.race([all(), late]).finally(() => clearTimeout(timer))
}

/** Say something as the page goes, and wait for no answer: the request outlives the page. One that
 * closes gets it out only when the console proved itself just now (`useLastWord` sees to that). One
 * that goes on with another screen has the time to ask first. */
export function sayLast(path: string, body: object): void {
  post(path, body, { keepalive: isSure() }).catch(() => undefined) // nobody is there to be told: the server lets go by itself, in time
}

/** Why the console did not prove itself, as the reader is told it. */
export const unknownTo = (error: unknown): unknown =>
  (error instanceof Unknown ? new Failure(error.stranger ? STRANGER() : STOPPED()) : error)
/** Have the console prove itself now: before the browser is given an address of its own to ask. */
export async function beSure(): Promise<void> {
  try {
    await sure(true)
  } catch (error) {
    throw unknownTo(error)
  }
}
/** What the server answers. It is asked who it is first, and its answer is believed only when it
 * proves that as well. */
async function answerOf(path: string, init: RequestInit): Promise<Response> {
  const { body, keepalive, signal } = init
  try {
    // a page that closes has no time to ask: a proof of the last second does, and without one nothing goes
    if (keepalive && !isSure()) throw new Unknown(false)
    const first = keepalive ? undefined : sure(!!body) // a body may hold what was typed
    if (first) await Promise.race([first, ...(signal ? [aborted(signal)] : [])])
    signal?.throwIfAborted()
    const { headers, check } = question()
    const answer = await fetch(path, { credentials: 'same-origin', redirect: 'error', cache: 'no-store', ...init, headers: { ...init.headers, ...headers } }).catch(() => {
      signal?.throwIfAborted()
      lost()
      throw new Unknown(false)
    })
    await check?.(answer.headers.get(PROOF))
    return answer
  } catch (error) {
    throw unknownTo(error)
  }
}
const aborted = (signal: AbortSignal) => new Promise<never>((_, failed) => {
  const now = () => failed(signal.reason as Error)
  if (signal.aborted) now()
  else signal.addEventListener('abort', now, { once: true })
})

// -- a page that is older than its console -------------------------------------------------------

const START = '/api/start'
/** Whether toft was updated since this page was loaded: parts of it, and what it asks for, may be
 * there no more. The shell says so (`shell/OlderPage.vue`). */
export const isOlder = ref(false)
let began: string | null = null
interface Toft { version: string; built: string }
/** The toft that answers, as `/api/start` says it. */
export function answeredBy({ version, built }: Toft): void {
  const now = `${version} ${built}`
  began ??= now
  isOlder.value = now !== began
}
/** Whether toft was updated: asked now, as something was refused that no page of its own asks for. */
export async function isUpdated(): Promise<boolean> {
  if (began !== null) await get<Toft>(START).then(answeredBy, () => undefined)
  return isOlder.value
}
/** For a test: a page that starts anew is of the first toft that answers it. */
export function forgetToft(): void {
  began = null
  isOlder.value = false
}
const NOT_OF_ITS_OWN = new Set(['NOT_FOUND', 'METHOD_NOT_ALLOWED', 'INVALID_REQUEST', UNREADABLE.code])
export const OLDER = 'PAGE_IS_OLDER'
const older = (message: string) => new Failure({ code: OLDER, message, hint: 'Reload the page. Its top says whether what you typed is kept.' })
/** Why `what`, a part of the page, could not be loaded: `error` says it, or an update of toft. */
export async function notLoaded(what: string, error: unknown, { code, hint }: { code: string; hint: string }): Promise<Failure> {
  if (await isUpdated()) return older(`${what} could not be loaded: toft was updated, and this page is of the one before`)
  const why = unknownTo(error)
  return new Failure({ code, message: `${what} could not be loaded`, hint: why instanceof Failure ? why.hint : hint })
}

async function ask<T>(path: string, init: RequestInit): Promise<T> {
  try {
    return await askOnce(path, init)
  } catch (error) {
    if (path === START || !(error instanceof Failure) || !NOT_OF_ITS_OWN.has(error.code) || !await isUpdated()) throw error
    throw older('toft was updated, and this page is of the one before: it asks for what is not there any more')
  }
}
async function askOnce<T>(path: string, init: RequestInit): Promise<T> {
  let said: unknown
  const answer = await answerOf(path, init)
  try {
    said = await answer.json()
  } catch {
    init.signal?.throwIfAborted()
    throw new Failure(UNREADABLE)
  }
  if (answer.ok && init.signal) besides.set(init.signal, [...warningsOf(init.signal), ...warningsIn(said)])
  return heard<T>(answer.ok, said)
}

/** Told of each answer: what was changed for it is kept for Ctrl+Z (`undos.ts`). */
let hear: (said: unknown) => void = () => undefined
export const onAnswer = (told: typeof hear): void => { hear = told }

/** What the server said, or why it did not do it. */
export function heard<T>(ok: boolean, said: unknown): T {
  const error = ok ? undefined : (said as { error?: Issue } | null)?.error
  isThere.value = error?.code !== NOT_LET_IN.code
  if (ok) {
    hear(said)
    return said as T
  }
  throw new Failure(error?.code === NOT_LET_IN.code ? NOT_LET_IN : error?.code ? error : UNREADABLE)
}
