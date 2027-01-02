// What the page asks of the console's server. The cookie the browser holds is sent by itself;
// the page never reads the token. No answer is believed that is not of this page's own console, and
// nothing is sent to anybody else (`recognise.ts`).
import { ref } from 'vue'
import { isOfBefore, isPassing, isSure, isThere, lost, newKey, ONCE, question, sure, Unknown } from './recognise'

export interface Issue {
  code: string
  message: string
  hint?: string | null
  /** Of a change that is not taken back: whether it can't be any more. The server says which of its
   * refusals are such an end; after any other one it can be tried again. */
  over?: boolean
  /** Of a change: whether nobody can tell that it was not made, as what the console answered got lost. */
  unsure?: boolean
  /** Whether the server could not answer, where another time it may: a file in use, a busy level, a bug.
   * What it refused for what was asked, it refuses again. */
  passing?: boolean
  /** Where in the text it was given, such as SQL, the words are that it is about: both from 1, and
   * the column and how many they are in characters, line ends too. */
  at?: { line: number; column: number; length: number } | null
  /** The level whose server said it, or whose things it names: no other level's page says those words
   * (`notices.ts`). None: it names nothing. */
  level?: string | null
}
export type Query = Record<string, string | number | boolean | null | undefined>

/** Why something was not done, in the server's words: what happened, and how to fix it. */
export class Failure extends Error implements Issue {
  readonly code: string
  readonly hint: string | null
  readonly over: boolean
  readonly unsure: boolean
  readonly passing: boolean
  readonly at: Issue['at']
  readonly level: string | null
  /** A copy that other words were put into is none (`tellFailure`). */
  declare private readonly asItCame: never

  constructor({ code, message, hint, over, unsure, passing, at, level }: Issue) {
    super(message)
    this.code = code
    this.hint = hint ?? null
    this.over = over ?? false
    this.unsure = unsure ?? false
    this.passing = passing ?? AWAY.has(code)
    this.at = at ?? null
    this.level = level ?? null
  }
}

const AGAIN = ' it again with toft console (or run.bat, run.sh), and open its link in this browser: '
/** What to do about a console that is gone: a tab at its usual address goes on. */
const reopen = (start = 'Start'): string => start + AGAIN + (isPassing.value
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
  unsure: true,
}
const LOST = 'the connection broke before the console said what came of this'
const LOOK = 'It may be done or not: look at what shows here before you do it again.'
const RESTARTED: Issue = {
  code: NOT_LET_IN.code, message: 'the console was started again before it said what came of this', hint: `${NOT_LET_IN.hint} ${LOOK}`, unsure: true,
}
const UNKNOWN = 'ANSWER_UNKNOWN' // the console says itself that it can't tell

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

/** The level that `path` is asked in; null for one of no level. */
export function levelOf(path: string): string | null {
  const [, level] = /^\/api\/levels\/([^/?]+)/.exec(path) ?? []
  return level === undefined ? null : decodeURIComponent(level)
}

/** What answers said besides, by the signal they were asked with: a level that can't be read
 * leaves its rows out, and only this says so. `usePoll` has the shell show it. */
const besides = new WeakMap<AbortSignal, Issue[]>()
export const warningsOf = (signal: AbortSignal): Issue[] => besides.get(signal) ?? []
/** The same of what was asked without one, for several who show it. */
export const alsoSaid = (signal: AbortSignal, said: Issue[]): void => void besides.set(signal, [...warningsOf(signal), ...said])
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
  if (how.signal) return answer // one that can be given up changes nothing
  lookWhen(answer)
  return sending(answer)
}
/** Has the page look at what there is now: a change was sent, and nobody can say what came of it. */
const looks = new Set<() => void>()
export const onUnsure = (look: () => void): void => { looks.add(look) }
/** Have it do so when the answer to `change` is lost. */
export function lookWhen(change: Promise<unknown>): void {
  change.catch((error: unknown) => { if (error instanceof Failure && error.unsure) for (const look of looks) look() })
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
/** Why nobody knows what came of a change that was sent. `gives`: it is one that can be given up,
 * which its own screen sends again or that only reads, so it has the words of any that failed. */
export function unsureOf(error: unknown, gives = false): unknown {
  if (!(error instanceof Unknown)) return error
  const said = error.stranger ? STRANGER() : STOPPED()
  if (gives) return new Failure({ ...said, unsure: true })
  return new Failure(error.stranger
    ? { code: said.code, message: `${LOST}, and another program answers at its address now`, hint: `${LOOK} Stop that one first, and don't open its page. ${reopen()}`, unsure: true }
    : { code: said.code, message: LOST, hint: `${LOOK} ${reopen('If the console is gone, start')}`, unsure: true })
}

interface Answer { ok: boolean; status: number; text: string | null; key?: string }
/** What the server answers. A change has a key of its own: when the answer to it gets lost, it is
 * asked for once more with the same one, and the server does nothing twice. */
async function answerOf(path: string, init: RequestInit): Promise<Answer> {
  let isSent = false
  try {
    const first = proven(init)
    if (first) await first // else it goes in this very moment: a browser's page that closes has no other
    if (init.method !== 'POST') return await send(path, init)
    const key = newKey()
    isSent = true
    try {
      return await send(path, init, key)
    } catch (error) {
      if (!key || !(error instanceof Unknown)) throw error
      await proven(init) // one of a page that closes ends here
      return await send(path, init, key)
    }
  } catch (error) {
    throw isSent ? unsureOf(error, !!init.signal) : unknownTo(error)
  }
}
/** Ask the server who it is, before anything goes to it: undefined when that is known. */
function proven({ body, keepalive, signal }: RequestInit): Promise<void> | undefined {
  // a page that closes has no time to ask: a proof of the last second does, and without one nothing goes
  if (keepalive && !isSure()) throw new Unknown(false)
  const first = keepalive ? undefined : sure(!!body) // a body may hold what was typed
  signal?.throwIfAborted()
  return first && signal ? Promise.race([first, aborted(signal)]) : first
}
/** Ask it. Its answer is believed only when it proves who it is as well. */
async function send(path: string, init: RequestInit, key?: string): Promise<Answer> {
  const { headers, check } = question()
  const gone = () => {
    init.signal?.throwIfAborted()
    lost()
    throw new Unknown(false)
  }
  const said = { ...init.headers, ...headers, ...(key && { [ONCE]: key }) }
  const answer = await fetch(path, { credentials: 'same-origin', redirect: 'error', cache: 'no-store', ...init, headers: said }).catch(gone)
  await check?.((name) => answer.headers.get(name))
  const text = await answer.text().catch(() => (init.method === 'POST' ? gone() : null))
  return { ok: answer.ok, status: answer.status, text, key }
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
const older = (message: string, unsure = false) => new Failure({ code: OLDER, message, hint: 'Reload the page. Its top says whether what you typed is kept.', unsure })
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
    throw older('toft was updated, and this page is of the one before: it asks for what is not there any more', error.unsure)
  }
}
async function askOnce<T>(path: string, init: RequestInit): Promise<T> {
  let said: unknown
  const { ok, status, text, key } = await answerOf(path, init)
  try {
    said = JSON.parse(text ?? '')
  } catch {
    init.signal?.throwIfAborted()
    throw new Failure(UNREADABLE)
  }
  if (ok && init.signal) alsoSaid(init.signal, warningsIn(said))
  return heard<T>(path, ok, said, key, status >= 500)
}

/** Told of each answer: what was changed for it is kept for Ctrl+Z (`undos.ts`). */
type Hears = (said: unknown, path: string) => void
const hear: Hears[] = []
export const onAnswer = (told: Hears): void => { hear.push(told) }

/** What the server said to what `path` was asked, or why it did not do it. `key`: that of the change it was asked
 * for. One that lets nobody in and was started again since then may have done it before. `passing`: see `Issue`. */
export function heard<T>(path: string, ok: boolean, said: unknown, key?: string, passing = false): T {
  const error = ok ? undefined : (said as { error?: Issue } | null)?.error
  isThere.value = error?.code !== NOT_LET_IN.code
  const level = levelOf(path)
  if (ok) {
    // what went wrong is said in the level it went wrong in, wherever its reader is by then
    for (const one of [...warningsIn(said), ...(said as { errors?: Issue[] | null } | null)?.errors ?? []]) one.level ??= level
    for (const told of hear) told(said, path)
    return said as T
  }
  if (error?.code === NOT_LET_IN.code) throw new Failure(key && isOfBefore(key) ? RESTARTED : NOT_LET_IN)
  throw new Failure(error?.code ? { ...error, unsure: error.code === UNKNOWN, passing, level } : UNREADABLE)
}
