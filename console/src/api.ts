// What the page asks of the console's server. The cookie the browser holds is sent by itself;
// the page never reads the token.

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

const STOPPED: Issue = {
  code: 'CONSOLE_STOPPED',
  message: 'the console does not answer',
  hint: 'Start it again with toft console (or run.bat, run.sh), and use the page that opens: each start has its own address.',
}
const UNREADABLE: Issue = {
  code: 'UNREADABLE_ANSWER',
  message: 'the console answered with something this page cannot read',
  hint: 'Reload the page: it may be older than the console.',
}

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
 * signal, or so that it outlives the page. */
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

/** Say something as the page goes, and wait for no answer: the request outlives the page. */
export function sayLast(path: string, body: object): void {
  void fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    credentials: 'same-origin', redirect: 'error', keepalive: true,
  }).catch(() => undefined) // nobody is there to be told: the server lets go by itself, in time
}

async function ask<T>(path: string, init: RequestInit): Promise<T> {
  let answer: Response
  let said: unknown
  try {
    answer = await fetch(path, { credentials: 'same-origin', redirect: 'error', ...init })
  } catch {
    init.signal?.throwIfAborted()
    throw new Failure(STOPPED)
  }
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
  if (ok) {
    hear(said)
    return said as T
  }
  const error = (said as { error?: Issue } | null)?.error
  throw new Failure(error?.code ? error : UNREADABLE)
}
