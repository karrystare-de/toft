// What the page asks of the console's server. The cookie the browser holds is sent by itself;
// the page never reads the token.

export interface Issue {
  code: string
  message: string
  hint?: string | null
}
export type Query = Record<string, string | number | boolean | null | undefined>

/** Why something was not done, in the server's words: what happened, and how to fix it. */
export class Failure extends Error implements Issue {
  readonly code: string
  readonly hint: string | null

  constructor({ code, message, hint }: Issue) {
    super(message)
    this.code = code
    this.hint = hint ?? null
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
        hint: 'Reload the page. If it stays, it is a bug in toft: report it with what you did.',
      })

/** The address of something in a level: `inLevel('acme', 'runs', id)`. */
export const inLevel = (level: string, ...path: string[]): string =>
  ['/api/levels', ...[level, ...path].map(encodeURIComponent)].join('/')

/** Read something. It never makes a run. */
export function get<T>(path: string, query: Query = {}, signal?: AbortSignal): Promise<T> {
  const given = Object.entries(query).filter(([, v]) => v !== null && v !== undefined && v !== '')
  const asked = new URLSearchParams(given.map(([k, v]) => [k, String(v)])).toString()
  return ask<T>(asked ? `${path}?${asked}` : path, { signal })
}

/** Change something, or start a job: a recorded run of the level. */
export function post<T>(path: string, body: object = {}): Promise<T> {
  return ask<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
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
  if (answer.ok) return said as T
  const error = (said as { error?: Issue } | null)?.error
  throw new Failure(error?.code ? error : UNREADABLE)
}
